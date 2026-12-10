using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace VlogCraft.Setup
{
    internal sealed class BuildIdentity
    {
        public string name { get; set; }
        public string channel { get; set; }
        public string version { get; set; }
        public string msiVersion { get; set; }
        public string productCode { get; set; }
        public string upgradeCode { get; set; }
        public string architecture { get; set; }
        public string commit { get; set; }
        public int build { get; set; }
        public string package { get; set; }
        public string packageHash { get; set; }
        public string editorHash { get; set; }
        public long packageSize { get; set; }

        internal string DisplayVersion
        {
            get { return version + " · build " + build + " · " + commit.Substring(0, 12); }
        }

        internal static BuildIdentity Embedded()
        {
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("setup.identity"))
            using (var reader = new StreamReader(stream))
                return Parse(reader.ReadToEnd());
        }

        internal static BuildIdentity Parse(string json)
        {
            return new JavaScriptSerializer().Deserialize<BuildIdentity>(json);
        }
    }

    internal sealed class Handoff
    {
        internal string Action, Product, Version, Proposed, Project, Notes;
        internal Process Parent;
        internal string Directory;

        internal static Handoff Parse(string[] args, Installation install)
        {
            if (args.Length == 0) return null;
            if (args[0] != "--update" && args[0] != "--uninstall")
                throw new SetupProblem("Setup could not read this launch request. Open the original Setup executable.");
            var options = new Dictionary<string, string>(StringComparer.Ordinal);
            for (int i = 1; i < args.Length; i += 2)
            {
                if (i + 1 >= args.Length || options.ContainsKey(args[i]))
                    throw new SetupProblem("Studio passed an incomplete maintenance request. Reopen Studio and try again.");
                options.Add(args[i], args[i + 1]);
            }
            var handoff = new Handoff
            {
                Action = args[0].Substring(2), Product = Field(options, "--expected-product"),
                Version = Field(options, "--expected-version"), Proposed = Field(options, "--expected-new-product"),
                Project = Field(options, "--project"), Notes = Field(options, "--notes"),
                Directory = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar),
            };
            int processId;
            if (!Installation.SamePath(Path.GetDirectoryName(handoff.Directory), install.Root) ||
                !Path.GetFileName(handoff.Directory).StartsWith("stage-", StringComparison.Ordinal) ||
                !int.TryParse(Field(options, "--parent"), out processId))
                throw new SetupProblem("Studio could not identify this maintenance handoff. Reopen Studio and try again.");
            string proposedVersion = Field(options, "--expected-new-version");
            string proposedCommit = Field(options, "--expected-new-commit");
            if ((handoff.Action == "update" && (install.Build.package == null ||
                 handoff.Proposed != install.Build.productCode ||
                 (proposedVersion != null && proposedVersion != install.Build.msiVersion) ||
                 (proposedCommit != null && proposedCommit != install.Build.commit))) ||
                (handoff.Action == "uninstall" && handoff.Product != install.Build.productCode))
                throw new SetupProblem("The installed build and maintenance request do not match.");
            try
            {
                var process = Process.GetProcessById(processId);
                if (!Installation.SamePath(process.MainModule.FileName, install.Executable))
                {
                    process.Dispose();
                    throw new SetupProblem("The maintenance request came from another installation.");
                }
                // Retain a handle to this specific process, even if its PID is reused.
                var handle = process.Handle;
                handoff.Parent = process;
                using (new FileStream(Path.Combine(handoff.Directory, "handoff.ready"), FileMode.CreateNew)) { }
            }
            catch (Exception ex)
            {
                if (!(ex is ArgumentException || ex is Win32Exception || ex is IOException)) throw;
                throw new SetupProblem("Setup could not confirm the editor handoff. Reopen Studio and try again.", ex.Message);
            }
            return handoff;
        }

        private static string Field(Dictionary<string, string> options, string key)
        {
            string value;
            return options.TryGetValue(key, out value) ? value : null;
        }

        internal void CleanPayload(string packageName)
        {
            if (Parent != null) Parent.Dispose();
            try
            {
                File.Delete(Path.Combine(Directory, "handoff.ready"));
                if (!String.IsNullOrEmpty(packageName))
                    File.Delete(Path.Combine(Directory, packageName));
            }
            catch (IOException) { /* The next Studio maintenance operation reaps closed stages. */ }
            catch (UnauthorizedAccessException) { }
        }
    }

    internal sealed class Snapshot
    {
        internal string Product, RegisteredVersion, DisplayVersion, Commit;
        internal int DesktopFeature;
        internal string DesktopTarget, StartTarget;
        internal bool ExecutableExists;

        internal bool Matches(Snapshot other)
        {
            return other != null && Product == other.Product && RegisteredVersion == other.RegisteredVersion &&
                Commit == other.Commit && DesktopFeature == other.DesktopFeature;
        }
    }

    internal sealed class SetupProblem : Exception
    {
        internal readonly string Detail;
        internal SetupProblem(string message, string detail = null) : base(message) { Detail = detail; }
    }

    internal sealed class TransactionResult
    {
        internal int Code;
        internal bool Verified, PreviousUsable;
        internal string Summary, Detail, Log;
    }

    internal sealed class Installation
    {
        private const uint PerUser = 2;
        private const int NoMoreItems = 259, Ok = 0, MoreData = 234;
        internal const int Cancelled = 1602, RebootRequired = 3010;
        private const string ExeName = "VlogCraftStudio.exe";
        private readonly string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

        internal readonly BuildIdentity Build;
        internal readonly string Location, Executable, Root, Package, StartShortcut, DesktopShortcut;
        internal readonly string ChannelLabel;

        internal Installation(BuildIdentity build)
        {
            Build = build;
            string name, upgrade;
            switch (build.channel)
            {
                case "daily":
                    name = "VlogCraft Studio";
                    upgrade = "{09FA364C-4D7B-4B43-A1CF-7D82A0B62F02}";
                    ChannelLabel = "Daily";
                    break;
                case "development":
                    name = "VlogCraft Studio Development";
                    upgrade = "{FE8621DD-B297-4852-8AA1-4DB04A690106}";
                    ChannelLabel = "Development";
                    break;
                default: throw new SetupProblem("Setup contains an invalid product channel.");
            }
            if (build.name != name || build.upgradeCode != upgrade || build.architecture != "x64")
                throw new SetupProblem("Setup contains an invalid product identity.");
            Location = Path.Combine(local, "Programs", name);
            Executable = Path.Combine(Location, ExeName);
            Root = Path.Combine(local, "VlogCraft", "Maintenance", build.channel);
            if (build.package != null)
            {
                if (Path.GetFileName(build.package) != build.package)
                    throw new SetupProblem("Setup contains an invalid Windows Installer filename.");
                Package = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, build.package);
            }
            StartShortcut = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs,
                Environment.SpecialFolderOption.DoNotVerify), name + ".lnk");
            DesktopShortcut = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory,
                Environment.SpecialFolderOption.DoNotVerify), name + ".lnk");
        }

        internal Snapshot ReadInstalled()
        {
            var product = new StringBuilder(39);
            var status = Native.MsiEnumRelatedProducts(Build.upgradeCode, 0, 0, product);
            if (status == NoMoreItems) return null;
            Check(status);
            string code = product.ToString();
            if (Native.MsiEnumRelatedProducts(Build.upgradeCode, 0, 1, product) != NoMoreItems ||
                ProductString(code, "State") != "5" || ProductString(code, "InstalledProductName") != Build.name)
                throw new SetupProblem("Windows Installer reports conflicting registrations for this channel.",
                    "Expected exactly one installed registration for the current Windows user.");
            string location = ProductString(code, "InstallLocation", true);
            if (!String.IsNullOrEmpty(location) && !SamePath(location, Location))
                throw new SetupProblem("The registered installation is outside the supported per-user folder.", location);
            var version = ProductString(code, "VersionString");
            var snapshot = new Snapshot
            {
                Product = code, RegisteredVersion = version, DisplayVersion = version,
                DesktopFeature = Native.MsiQueryFeatureState(code, "DesktopShortcut"),
                DesktopTarget = ReadShortcut(DesktopShortcut), StartTarget = ReadShortcut(StartShortcut),
                ExecutableExists = File.Exists(Executable),
            };
            var marker = Path.Combine(Location, "_internal", "development-channel");
            if (snapshot.ExecutableExists && File.Exists(marker) != (Build.channel == "development"))
                throw new SetupProblem("The files at the registered location belong to a different VlogCraft channel.");
            string manifest = Path.Combine(Location, "_internal", "installation.json");
            if (File.Exists(manifest))
            {
                var installed = BuildIdentity.Parse(File.ReadAllText(manifest));
                if (installed.channel != Build.channel || installed.name != Build.name ||
                    installed.upgradeCode != Build.upgradeCode || installed.productCode != code ||
                    installed.msiVersion != version || !SamePath(location, Location))
                    throw new SetupProblem("The installed build identity differs from its Windows Installer registration.");
                snapshot.DisplayVersion = installed.DisplayVersion;
                snapshot.Commit = installed.commit;
            }
            return snapshot;
        }

        internal void ValidateHandoff(Handoff handoff, Snapshot current)
        {
            if (current == null || current.Product != handoff.Product || current.RegisteredVersion != handoff.Version)
                throw new SetupProblem("The target changed after Studio prepared maintenance. Reopen Studio and try again.");
        }

        internal TransactionResult Run(string action, Snapshot expected, bool desktop, Handoff handoff,
            Action<string, int?, bool> progress, CancellationToken cancel)
        {
            string log = null;
            int code = -1;
            var engine = new Engine(progress, cancel);
            try
            {
                string preparation = handoff == null ? "Preparing Windows Installer…" : "Waiting for Studio to close…";
                progress(preparation, null, true);
                if (handoff != null && handoff.Parent != null)
                {
                    var limit = Stopwatch.StartNew();
                    while (!handoff.Parent.WaitForExit(100))
                    {
                        cancel.ThrowIfCancellationRequested();
                        if (limit.Elapsed.TotalMinutes >= 2)
                            throw new SetupProblem("Studio is still closing. Setup made no changes. Retry after Studio has closed.");
                    }
                }
                Directory.CreateDirectory(Root);
                using (Acquire("operation.lock", "Another Setup or Studio window is already handling maintenance."))
                using (Acquire("editors.lock", "Close every project window in this channel, then retry."))
                {
                    CheckEditorProcesses();
                    var current = ReadInstalled();
                    if ((expected == null && current != null) || (expected != null && !expected.Matches(current)))
                        throw new SetupProblem("The target changed after Setup opened. Review the current installation and retry.");
                    if (handoff != null) ValidateHandoff(handoff, current);
                    ValidateAction(action, current);
                    string logs = Path.Combine(Root, "logs");
                    Directory.CreateDirectory(logs);
                    log = Path.Combine(logs, DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff") + "-" + action + ".log");

                    using (var payload = action == "uninstall" ? null : OpenPayload(progress, cancel))
                    {
                        cancel.ThrowIfCancellationRequested();
                        code = engine.Run(action, current, Package, desktop, log);
                    }

                    progress("Checking Windows Installer registration and shortcuts…", null, false);
                    var after = ReadInstalled();
                    bool previous = Usable(expected, after);
                    if (code == RebootRequired || code == 1641)
                        return Result(code, false, previous, "Windows reports that a restart is required. Restart Windows before opening Studio or running Setup again.", engine, log);
                    if (code == Cancelled && engine.FilesInUse)
                        return Result(1603, false, previous, ExplainError(code, true, previous, expected != null), engine, log);
                    if (code == Cancelled)
                        return Result(code, StateUnchanged(expected, after), previous,
                            StateUnchanged(expected, after)
                            ? "Windows Installer cancelled the operation. The original installation state was verified."
                            : "Windows Installer cancelled the operation. Setup could not confirm the original state.", engine, log);
                    if (code != Ok)
                        return Result(code, false, previous, ExplainError(code, engine.FilesInUse, previous, expected != null), engine, log);
                    bool correct = action == "uninstall"
                        ? after == null && !File.Exists(Executable) && !File.Exists(StartShortcut) && !File.Exists(DesktopShortcut)
                        : after != null && after.Product == Build.productCode && after.RegisteredVersion == Build.msiVersion &&
                          after.Commit == Build.commit && after.ExecutableExists && FileHash(Executable) == Build.editorHash &&
                          SamePath(after.StartTarget, Executable) &&
                          ((expected == null ? desktop : expected.DesktopFeature == 3)
                          ? after.DesktopFeature == 3 && SamePath(after.DesktopTarget, Executable)
                          : after.DesktopFeature != 3 && !File.Exists(DesktopShortcut));
                    return Result(code, correct, previous, correct ? null :
                        "Windows Installer completed, but Setup could not verify the expected product and shortcuts.", engine, log);
                }
            }
            catch (OperationCanceledException)
            {
                return Result(Cancelled, true, UsableNow(expected), "Setup cancelled before Windows Installer made any changes.", engine, log);
            }
            catch (SetupProblem error)
            {
                engine.Extra(error.Detail);
                return Result(code, false, UsableNow(expected), error.Message, engine, log);
            }
            catch (Exception error)
            {
                engine.Extra(error.Message);
                return Result(code, false, UsableNow(expected), "Setup could not finish this operation. Review Details and retry.", engine, log);
            }
        }

        private bool UsableNow(Snapshot expected)
        {
            try { return Usable(expected, ReadInstalled()); }
            catch { return false; }
        }

        private bool Usable(Snapshot before, Snapshot after)
        {
            return before != null && before.Matches(after) && after.ExecutableExists && SamePath(after.StartTarget, Executable);
        }

        private bool StateUnchanged(Snapshot before, Snapshot after)
        {
            return before == null ? after == null && !File.Exists(Executable) : Usable(before, after);
        }

        private void ValidateAction(string action, Snapshot current)
        {
            if (action == "install" && current != null ||
                action == "repair" && (current == null || current.Product != Build.productCode ||
                                       current.RegisteredVersion != Build.msiVersion || current.Commit != Build.commit) ||
                action == "update" && (current == null || current.Product == Build.productCode ||
                                       new Version(current.RegisteredVersion) >= new Version(Build.msiVersion)) ||
                action == "uninstall" && current == null)
                throw new SetupProblem("This operation no longer matches the registered product.");
        }

        private FileStream Acquire(string name, string message)
        {
            try { return new FileStream(Path.Combine(Root, name), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException error) { throw new SetupProblem(message, error.Message); }
        }

        private void CheckEditorProcesses()
        {
            foreach (var process in Process.GetProcessesByName(Path.GetFileNameWithoutExtension(ExeName)))
            {
                using (process)
                {
                    try
                    {
                        if (SamePath(process.MainModule.FileName, Executable))
                            throw new SetupProblem("Close every project window in this channel, then retry.");
                    }
                    catch (InvalidOperationException) { }
                    catch (Win32Exception error)
                    {
                        // Other Windows users may own processes we cannot inspect. Per-user
                        // editor leases still protect this installation from a launch race.
                        if (error.NativeErrorCode != 5 && error.NativeErrorCode != 299) throw;
                    }
                }
            }
        }

        private FileStream OpenPayload(Action<string, int?, bool> progress, CancellationToken cancel)
        {
            if (Package == null || !File.Exists(Package))
                throw new SetupProblem("Setup cannot find its Windows Installer package. Place the original MSI beside Setup and retry.", Package);
            var drive = new DriveInfo(Path.GetPathRoot(Location));
            if (drive.AvailableFreeSpace < Build.packageSize * 2 + 64 * 1024 * 1024)
                throw new SetupProblem("The installation drive is low on space. Free space and retry.");
            progress("Verifying the Windows Installer package…", null, true);
            var payload = File.Open(Package, FileMode.Open, FileAccess.Read, FileShare.Read);
            try
            {
                if (payload.Length != Build.packageSize)
                    throw new SetupProblem("The Windows Installer package is incomplete or belongs to another build.", Package);
                using (var digest = SHA256.Create())
                {
                    var block = new byte[256 * 1024];
                    long read = 0;
                    int count;
                    while ((count = payload.Read(block, 0, block.Length)) != 0)
                    {
                        cancel.ThrowIfCancellationRequested();
                        digest.TransformBlock(block, 0, count, block, 0);
                        read += count;
                        progress("Verifying the Windows Installer package…", (int)(100 * read / payload.Length), true);
                    }
                    digest.TransformFinalBlock(new byte[0], 0, 0);
                    string actual = BitConverter.ToString(digest.Hash).Replace("-", "").ToLowerInvariant();
                    if (actual != Build.packageHash)
                        throw new SetupProblem("The Windows Installer package failed verification. Use the original matching artifacts.", Package);
                }
                CheckPackage();
                return payload;
            }
            catch
            {
                payload.Dispose();
                throw;
            }
        }

        private static string FileHash(string file)
        {
            using (var stream = File.OpenRead(file))
            using (var hash = SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        private void CheckPackage()
        {
            uint database;
            Check(Native.MsiOpenDatabase(Package, IntPtr.Zero, out database));
            try
            {
                if (PackageProperty(database, "ProductCode") != Build.productCode ||
                    PackageProperty(database, "UpgradeCode") != Build.upgradeCode ||
                    PackageProperty(database, "ProductName") != Build.name ||
                    PackageProperty(database, "ProductVersion") != Build.msiVersion ||
                    PackageProperty(database, "VLOGCRAFTBUILD") != Build.commit)
                    throw new SetupProblem("The Windows Installer package belongs to another build or channel.");
            }
            finally { Native.MsiCloseHandle(database); }
        }

        private static string PackageProperty(uint database, string key)
        {
            uint view, record;
            Check(Native.MsiDatabaseOpenView(database,
                "SELECT `Value` FROM `Property` WHERE `Property` = '" + key + "'", out view));
            try
            {
                Check(Native.MsiViewExecute(view, 0));
                Check(Native.MsiViewFetch(view, out record));
                try { return RecordString(record, 1); }
                finally { Native.MsiCloseHandle(record); }
            }
            finally { Native.MsiCloseHandle(view); }
        }

        internal static string RecordString(uint record, uint field)
        {
            var size = new StringBuilder(512);
            uint length = (uint)size.Capacity;
            uint code = Native.MsiRecordGetString(record, field, size, ref length);
            if (code == MoreData && length < 16000)
            {
                size = new StringBuilder((int)length + 1);
                length = (uint)size.Capacity;
                code = Native.MsiRecordGetString(record, field, size, ref length);
            }
            return code == Ok ? size.ToString().Trim() : "";
        }

        private static string ProductString(string product, string key, bool optional = false)
        {
            var value = new StringBuilder(32768);
            uint size = (uint)value.Capacity;
            var code = Native.MsiGetProductInfoEx(product, null, PerUser, key, value, ref size);
            if (optional && code == 1608) return "";
            Check(code);
            return value.ToString();
        }

        private static string ReadShortcut(string path)
        {
            if (!File.Exists(path)) return null;
            object shell = null, shortcut = null;
            try
            {
                shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
                shortcut = shell.GetType().InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { path });
                return (string)shortcut.GetType().InvokeMember("TargetPath", BindingFlags.GetProperty, null, shortcut, null);
            }
            catch (COMException) { return ""; }
            finally
            {
                if (shortcut != null) Marshal.FinalReleaseComObject(shortcut);
                if (shell != null) Marshal.FinalReleaseComObject(shell);
            }
        }

        private static string ExplainError(int code, bool inUse, bool previous, bool wasInstalled)
        {
            string state = previous ? " The previous installation is still usable." :
                wasInstalled ? " Setup could not confirm that the previous installation is usable." : "";
            if (inUse || code == 1618)
                return (inUse ? "Files are still in use. Close the programs using this installation and retry." :
                    "Another Windows Installer transaction is running. Wait for it to finish and retry.") + state;
            if (code == 1612 || code == 1619)
                return "Windows Installer could not open the required package. Use the original matching artifacts and retry." + state;
            if (code == 1638)
                return "A different build is already registered for this channel. Open Setup again to review it." + state;
            return "Windows Installer returned error " + code + ". Review Details before retrying." + state;
        }

        private static TransactionResult Result(int code, bool verified, bool previous, string text, Engine engine, string log)
        {
            return new TransactionResult
            {
                Code = code, Verified = verified, PreviousUsable = previous,
                Summary = text, Detail = engine.Details, Log = log,
            };
        }

        internal static bool SamePath(string first, string second)
        {
            return !String.IsNullOrEmpty(first) && !String.IsNullOrEmpty(second) &&
                String.Equals(Path.GetFullPath(first).TrimEnd('\\'), Path.GetFullPath(second).TrimEnd('\\'),
                              StringComparison.OrdinalIgnoreCase);
        }

        internal static void Check(uint code)
        {
            if (code != Ok) throw new SetupProblem("Windows Installer could not read the installation.", "Installer status " + code + ".");
        }

        internal bool CanLaunch
        {
            get
            {
                using (var identity = WindowsIdentity.GetCurrent())
                    return !new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
            }
        }

        internal void Launch(string project)
        {
            if (!CanLaunch) throw new SetupProblem("Open Studio from the Start menu to use your normal Windows permissions.");
            if (!File.Exists(Executable)) throw new SetupProblem("Windows Installer no longer reports a usable Studio executable.");
            var options = new ProcessStartInfo(Executable)
            {
                WorkingDirectory = Location, UseShellExecute = false,
                Arguments = String.IsNullOrEmpty(project) ? "" : "--project " + Quote(project),
            };
            // Studio picks up backend paths afresh, while retaining the user's
            // preference root and the exact project supplied by the editor.
            foreach (string key in new[] { "VLOGCRAFT_WORK", "VLOGCRAFT_PROJECT", "_PYI_APPLICATION_HOME_DIR",
                                           "_PYI_PARENT_PROCESS_LEVEL", "_PYI_ARCHIVE_FILE" })
                options.EnvironmentVariables.Remove(key);
            using (Process.Start(options)) { }
        }

        private static string Quote(string value)
        {
            var text = new StringBuilder("\"");
            int slashes = 0;
            foreach (char character in value)
            {
                if (character == '\\') { slashes++; continue; }
                text.Append('\\', character == '"' ? slashes * 2 + 1 : slashes);
                text.Append(character);
                slashes = 0;
            }
            return text.Append('\\', slashes * 2).Append('"').ToString();
        }
    }

    internal sealed class Engine
    {
        private const int Fatal = 1, Error = 2, Warning = 3, Files = 5, ActionStart = 8,
            Progress = 10, Common = 11, RestartManagerFiles = 25;
        private const int InstallUiNone = 2, ReturnCancel = 2, ReturnOk = 1;
        private readonly Action<string, int?, bool> report;
        private readonly CancellationToken cancel;
        private readonly List<string> messages = new List<string>();
        private string stage = "Windows Installer is applying changes…";
        private bool canCancel = true;
        private bool forward = true, generating;
        private int total, position;
        internal bool FilesInUse;
        internal string Details { get { return String.Join(Environment.NewLine, messages); } }

        internal Engine(Action<string, int?, bool> report, CancellationToken cancel)
        {
            this.report = report;
            this.cancel = cancel;
        }

        internal void Extra(string text)
        {
            if (!String.IsNullOrWhiteSpace(text) && messages.Count < 32)
                messages.Add(text);
        }

        internal int Run(string action, Snapshot target, string package, bool desktop, string log)
        {
            IntPtr parent = IntPtr.Zero;
            int previous = Native.MsiSetInternalUI(InstallUiNone, ref parent);
            var callback = new Native.ExternalUI(OnMessage);
            Native.ExternalUI old;
            uint flags = (1u << Fatal) | (1u << Error) | (1u << Warning) | (1u << Files) | (1u << ActionStart) |
                (1u << Progress) | (1u << Common) | (1u << RestartManagerFiles);
            Installation.Check(Native.MsiSetExternalUIRecord(callback, flags, IntPtr.Zero, out old));
            try
            {
                // Windows Installer owns this transaction and its rollback.
                Native.MsiEnableLog(0x1fff, log, 0);
                string settings = "REBOOT=ReallySuppress MSIDISABLERMRESTART=1";
                switch (action)
                {
                    case "uninstall":
                        return (int)Native.MsiConfigureProductEx(target.Product, 0, 2, settings + " REMOVE=ALL");
                    case "repair":
                        settings += " REINSTALL=ALL REINSTALLMODE=amus";
                        break;
                    case "install":
                        settings += desktop ? " ADDLOCAL=Editor,DesktopShortcut" : " ADDLOCAL=Editor REMOVE=DesktopShortcut";
                        break;
                }
                return (int)Native.MsiInstallProduct(package, settings);
            }
            finally
            {
                Native.MsiEnableLog(0, null, 0);
                Native.MsiSetExternalUIRecord(old, 0, IntPtr.Zero, out callback);
                Native.MsiSetInternalUI(previous, ref parent);
            }
        }

        private int OnMessage(IntPtr unused, uint message, uint record)
        {
            try
            {
                uint type = message >> 24;
                if (type == Fatal || type == Error || type == Warning)
                    Extra(Formatted(record));
                if (type == Common && Native.MsiRecordGetInteger(record, 1) == 2)
                {
                    canCancel = Native.MsiRecordGetInteger(record, 2) != 0;
                    report(stage, Percent(), canCancel);
                }
                if (type == Files || type == RestartManagerFiles)
                {
                    FilesInUse = true;
                    Extra(Formatted(record));
                    return ReturnCancel;
                }
                if (type == ActionStart)
                {
                    string action = Installation.RecordString(record, 1);
                    string description = Installation.RecordString(record, 2);
                    if (action.StartsWith("Rollback", StringComparison.OrdinalIgnoreCase))
                    {
                        stage = "Windows Installer is restoring the previous state…";
                        canCancel = false;
                    }
                    else if (!String.IsNullOrEmpty(description)) stage = description;
                    report(stage, Percent(), canCancel);
                }
                if (type == Progress)
                {
                    int kind = Native.MsiRecordGetInteger(record, 1);
                    int ticks = Native.MsiRecordGetInteger(record, 2);
                    switch (kind)
                    {
                        case 0:
                            total = ticks;
                            forward = Native.MsiRecordGetInteger(record, 3) == 0;
                            generating = Native.MsiRecordGetInteger(record, 4) == 1;
                            position = forward ? 0 : ticks;
                            break;
                        case 2: position += forward ? ticks : -ticks; break;
                        case 3: total += ticks; break;
                    }
                    report(stage, Percent(), canCancel);
                }
                if ((type == ActionStart || type == Progress) && canCancel && cancel.IsCancellationRequested)
                {
                    stage = "Cancellation requested. Waiting for Windows Installer to finish…";
                    report(stage, null, false);
                    return ReturnCancel;
                }
                return type == ActionStart || type == Progress ? ReturnOk : 0;
            }
            catch
            {
                return 0;
            }
        }

        private int? Percent()
        {
            if (total <= 0 || generating || !forward) return null;
            return Math.Max(0, Math.Min((int)(position * 100L / total), 100));
        }

        private static string Formatted(uint record)
        {
            var text = new StringBuilder(4096);
            uint length = (uint)text.Capacity;
            return Native.MsiFormatRecord(0, record, text, ref length) == 0 ? text.ToString().Trim() : "";
        }
    }

    internal static class Native
    {
        [UnmanagedFunctionPointer(CallingConvention.Winapi)]
        internal delegate int ExternalUI(IntPtr context, uint type, uint record);

        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiEnumRelatedProducts(string upgrade, uint reserved, uint index, StringBuilder product);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiGetProductInfoEx(string product, string sid, uint context, string property, StringBuilder value, ref uint size);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern int MsiQueryFeatureState(string product, string feature);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiOpenDatabase(string package, IntPtr persist, out uint database);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiDatabaseOpenView(uint database, string sql, out uint view);
        [DllImport("msi.dll")]
        internal static extern uint MsiViewExecute(uint view, uint record);
        [DllImport("msi.dll")]
        internal static extern uint MsiViewFetch(uint view, out uint record);
        [DllImport("msi.dll")]
        internal static extern uint MsiCloseHandle(uint handle);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiRecordGetString(uint record, uint field, StringBuilder value, ref uint size);
        [DllImport("msi.dll")]
        internal static extern int MsiRecordGetInteger(uint record, uint field);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiFormatRecord(uint install, uint record, StringBuilder value, ref uint size);
        [DllImport("msi.dll")]
        internal static extern int MsiSetInternalUI(int level, ref IntPtr owner);
        [DllImport("msi.dll")]
        internal static extern uint MsiSetExternalUIRecord(ExternalUI handler, uint messages, IntPtr context, out ExternalUI previous);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiEnableLog(uint mode, string file, uint attributes);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiInstallProduct(string package, string settings);
        [DllImport("msi.dll", CharSet = CharSet.Unicode)]
        internal static extern uint MsiConfigureProductEx(string product, int level, int installState, string settings);
    }
}
