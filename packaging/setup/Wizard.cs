using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace VlogCraft.Setup
{
    internal static class Program
    {
        [DllImport("user32.dll")]
        private static extern bool SetProcessDpiAwarenessContext(IntPtr context);

        [STAThread]
        private static int Main(string[] args)
        {
            // A single executable is usable before Studio and WebView2 are installed.
            SetProcessDpiAwarenessContext(new IntPtr(-4));
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Installation installation = null;
            Handoff handoff = null;
            string startupError = null;
            try
            {
                installation = new Installation(BuildIdentity.Embedded());
                handoff = Handoff.Parse(args, installation);
            }
            catch (Exception error) { startupError = error.Message; }
            using (var wizard = new Wizard(installation, handoff, startupError))
            {
                try
                {
                    Application.Run(wizard);
                    return wizard.ExitCode;
                }
                finally
                {
                    if (handoff != null) handoff.CleanPayload(installation.Build.package);
                }
            }
        }
    }

    internal static class Palette
    {
        internal static readonly bool HighContrast = SystemInformation.HighContrast;
        internal static readonly Color Base = HighContrast ? SystemColors.Window : Color.Black;
        internal static readonly Color Panel = HighContrast ? SystemColors.Window : Color.FromArgb(14, 14, 14);
        internal static readonly Color Button = HighContrast ? SystemColors.ButtonFace : Color.FromArgb(29, 29, 29);
        internal static readonly Color Hover = HighContrast ? SystemColors.Highlight : Color.FromArgb(46, 46, 46);
        internal static readonly Color Pressed = HighContrast ? SystemColors.Highlight : Color.FromArgb(54, 54, 54);
        internal static readonly Color Border = HighContrast ? SystemColors.WindowText : Color.FromArgb(66, 66, 66);
        internal static readonly Color Text = HighContrast ? SystemColors.WindowText : Color.FromArgb(238, 238, 238);
        internal static readonly Color Detail = HighContrast ? SystemColors.WindowText : Color.FromArgb(183, 183, 183);
        internal static readonly Color Disabled = HighContrast ? SystemColors.GrayText : Color.FromArgb(132, 132, 132);
        internal static readonly Color Accent = HighContrast ? SystemColors.Highlight : Color.FromArgb(212, 188, 152);
        internal static readonly Color Focus = HighContrast ? SystemColors.Highlight : Color.FromArgb(242, 217, 173);
        internal static readonly Color Danger = HighContrast ? SystemColors.WindowText : Color.FromArgb(255, 170, 160);
        internal static readonly Color Success = HighContrast ? SystemColors.WindowText : Color.FromArgb(165, 202, 178);
    }

    internal sealed class ActionButton : Button
    {
        private readonly bool primary;
        private bool hot, pressed;

        internal ActionButton(string text, bool primary, int tab)
        {
            this.primary = primary;
            Text = text;
            AccessibleName = text;
            TabIndex = tab;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            Padding = new Padding(12, 6, 12, 6);
            MinimumSize = new Size(86, 34);
            Margin = new Padding(8, 0, 0, 0);
            UseVisualStyleBackColor = Palette.HighContrast;
            FlatStyle = Palette.HighContrast ? FlatStyle.System : FlatStyle.Flat;
            if (!Palette.HighContrast)
            {
                FlatAppearance.BorderSize = 0;
                SetStyle(ControlStyles.OptimizedDoubleBuffer, true);
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            if (Palette.HighContrast)
            {
                base.OnPaint(e);
                return;
            }
            var g = e.Graphics;
            g.Clear(Palette.Base);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            float scale = g.DpiX / 96f;
            var box = new RectangleF(1, 1, Width - 3, Height - 3);
            using (var shape = Rounded(box, scale * 5))
            {
                var fill = primary && Enabled ? Palette.Accent : Palette.Button;
                if (Enabled && (hot || pressed))
                    fill = primary ? (pressed ? Color.FromArgb(190, 166, 132) : Palette.Focus) :
                        pressed ? Palette.Pressed : Palette.Hover;
                using (var brush = new SolidBrush(fill)) g.FillPath(brush, shape);
                using (var pen = new Pen(Focused ? Palette.Focus : Palette.Border, Focused ? 2 * scale : 1))
                    g.DrawPath(pen, shape);
                if (Focused && primary)
                {
                    var inner = RectangleF.Inflate(box, -3 * scale, -3 * scale);
                    using (var outline = Rounded(inner, scale * 2))
                    using (var pen = new Pen(Palette.Base, scale)) g.DrawPath(pen, outline);
                }
            }
            var foreground = Enabled ? (primary ? Palette.Base : Palette.Text) : Palette.Disabled;
            TextRenderer.DrawText(g, Text, Font, ClientRectangle, foreground,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
        }

        private static GraphicsPath Rounded(RectangleF rect, float radius)
        {
            var path = new GraphicsPath();
            float span = 2 * radius;
            path.AddArc(rect.X, rect.Y, span, span, 180, 90);
            path.AddArc(rect.Right - span, rect.Y, span, span, 270, 90);
            path.AddArc(rect.Right - span, rect.Bottom - span, span, span, 0, 90);
            path.AddArc(rect.X, rect.Bottom - span, span, span, 90, 90);
            path.CloseFigure();
            return path;
        }

        protected override void OnMouseEnter(EventArgs e) { hot = true; Invalidate(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hot = pressed = false; Invalidate(); base.OnMouseLeave(e); }
        protected override void OnMouseDown(MouseEventArgs e) { pressed = true; Invalidate(); base.OnMouseDown(e); }
        protected override void OnMouseUp(MouseEventArgs e) { pressed = false; Invalidate(); base.OnMouseUp(e); }
        protected override void OnGotFocus(EventArgs e) { Invalidate(); base.OnGotFocus(e); }
        protected override void OnLostFocus(EventArgs e) { Invalidate(); base.OnLostFocus(e); }
    }

    internal sealed class ProgressTrack : Control
    {
        private int? value;

        internal ProgressTrack()
        {
            AccessibleName = "Installer progress";
            AccessibleRole = AccessibleRole.ProgressBar;
            Height = 7;
            TabStop = false;
            SetStyle(ControlStyles.OptimizedDoubleBuffer, true);
        }

        internal int? Percent
        {
            set
            {
                if (this.value == value) return;
                this.value = value;
                AccessibleDescription = value.HasValue ? value.Value + " percent" : "In progress, time remaining unknown";
                AccessibilityNotifyClients(AccessibleEvents.DescriptionChange, -1);
                Invalidate();
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.Clear(Palette.Panel);
            using (var border = new Pen(Palette.Border)) e.Graphics.DrawRectangle(border, 0, 0, Width - 1, Height - 1);
            using (var fill = new SolidBrush(Palette.Accent))
            {
                int active = value.HasValue ? (Width - 2) * value.Value / 100 : Math.Min(Width - 2, Height * 3);
                e.Graphics.FillRectangle(fill, 1, 1, active, Height - 2);
            }
        }
    }

    internal sealed class Wizard : Form
    {
        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int enabled, int size);
        [DllImport("user32.dll")]
        private static extern uint GetDpiForWindow(IntPtr hwnd);
        [DllImport("uxtheme.dll", CharSet = CharSet.Unicode)]
        private static extern int SetWindowTheme(IntPtr hwnd, string app, string idList);

        private readonly Installation install;
        private readonly Handoff handoff;
        private readonly string startupError;
        private readonly Font heading, brand, small, regular;
        private readonly Image logo;
        private readonly Panel scroll;
        private readonly FlowLayoutPanel body, footer;
        private readonly TableLayoutPanel masthead;
        private readonly Label productTitle, productVersion;
        private readonly System.Windows.Forms.Timer heartbeat;
        private Snapshot current;
        private CheckBox desktop;
        private Label stage;
        private ProgressTrack track;
        private ActionButton cancel;
        private CancellationTokenSource cancellation;
        private bool running, cancellable;
        private TaskProgress pending;
        private string action;
        private bool updateFinished, relaunchAvailable;

        internal int ExitCode = Installation.Cancelled;

        internal Wizard(Installation install, Handoff handoff, string startupError)
        {
            this.install = install;
            this.handoff = handoff;
            this.startupError = startupError;
            Text = (install == null ? "VlogCraft Studio" : install.Build.name) + " Setup";
            BackColor = Palette.Base;
            ForeColor = Palette.Text;
            regular = new Font("Segoe UI", 10);
            heading = new Font("Segoe UI Semibold", 18);
            brand = new Font("Segoe UI Semibold", 13);
            small = new Font("Segoe UI", 9);
            Font = regular;
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            SizeGripStyle = SizeGripStyle.Show;
            StartPosition = FormStartPosition.CenterScreen;
            DoubleBuffered = true;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);

            var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, BackColor = Palette.Base };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

            masthead = new TableLayoutPanel
            {
                Dock = DockStyle.Top, ColumnCount = 2, AutoSize = true, Padding = new Padding(22, 16, 22, 13),
            };
            masthead.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 59));
            masthead.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            using (var image = Assembly.GetExecutingAssembly().GetManifestResourceStream("setup.logo"))
            using (var source = Image.FromStream(image))
                logo = new Bitmap(source);
            masthead.Controls.Add(new PictureBox
            {
                Image = logo, SizeMode = PictureBoxSizeMode.Zoom, Size = new Size(46, 46),
                Margin = new Padding(0, 2, 0, 0), TabStop = false,
            }, 0, 0);
            var wordmark = new TableLayoutPanel { Dock = DockStyle.Fill, AutoSize = true, ColumnCount = 1, Margin = Padding.Empty };
            productTitle = MakeLabel(install == null ? "VlogCraft Studio" : install.Build.name, brand, Palette.Text);
            wordmark.Controls.Add(productTitle);
            if (install != null)
            {
                productVersion = MakeLabel(install.ChannelLabel + " channel  ·  " + install.Build.version +
                    " · build " + install.Build.build, small, Palette.Detail);
                wordmark.Controls.Add(productVersion);
            }
            masthead.Controls.Add(wordmark, 1, 0);
            var header = new Panel { Dock = DockStyle.Top, AutoSize = true };
            header.Controls.Add(masthead);
            header.Controls.Add(new Panel { Height = 1, Dock = DockStyle.Bottom, BackColor = Palette.Border });
            layout.Controls.Add(header, 0, 0);

            body = new FlowLayoutPanel
            {
                Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
                FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = Padding.Empty, Padding = new Padding(22, 16, 22, 16),
            };
            scroll = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Margin = Padding.Empty };
            scroll.Controls.Add(body);
            scroll.Resize += delegate { FitBody(); };
            scroll.HandleCreated += delegate { if (!Palette.HighContrast) SetWindowTheme(scroll.Handle, "DarkMode_Explorer", null); };
            layout.Controls.Add(scroll, 0, 1);

            footer = new FlowLayoutPanel
            {
                Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, WrapContents = true,
                FlowDirection = FlowDirection.RightToLeft, Margin = Padding.Empty, Padding = new Padding(14, 10, 22, 13),
            };
            var buttons = new Panel { Dock = DockStyle.Top, AutoSize = true };
            buttons.Controls.Add(footer);
            buttons.Controls.Add(new Panel { Height = 1, Dock = DockStyle.Top, BackColor = Palette.Border });
            layout.Controls.Add(buttons, 0, 2);
            Controls.Add(layout);

            heartbeat = new System.Windows.Forms.Timer { Interval = 75 };
            heartbeat.Tick += delegate { PresentProgress(); };
            Load += delegate { FitInitialWindow(); };
            Shown += async delegate { await Inspect(); };
            FormClosing += GuardClose;
            Page("Opening Setup", "Reading the current Windows Installer registration…");
        }

        private void FitInitialWindow()
        {
            double scale = Math.Max(96, GetDpiForWindow(Handle)) / 96d;
            var work = Screen.FromHandle(Handle).WorkingArea;
            ClientSize = new Size(Math.Min((int)(544 * scale), work.Width - 48),
                Math.Min((int)(392 * scale), work.Height - 72));
            MinimumSize = new Size(Math.Min((int)(330 * scale), work.Width - 32),
                Math.Min((int)(290 * scale), work.Height - 40));
            CenterToScreen();
            FitBody();
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            if (!Palette.HighContrast)
            {
                int dark = 1;
                DwmSetWindowAttribute(Handle, 20, ref dark, sizeof(int));
            }
        }

        private async Task Inspect()
        {
            if (startupError != null)
            {
                Failure(startupError, null, null);
                return;
            }
            try
            {
                current = await Task.Run(() => install.ReadInstalled());
                if (IsDisposed) return;
                if (handoff != null)
                {
                    install.ValidateHandoff(handoff, current);
                    if (handoff.Action == "update") await Execute("update");
                    else ConfirmRemoval();
                }
                else Welcome();
            }
            catch (Exception error)
            {
                var problem = error as SetupProblem;
                if (!IsDisposed) Failure(error.Message, problem == null ? null : problem.Detail, null);
            }
        }

        private void Welcome()
        {
            if (current == null)
            {
                Page("Welcome to Setup", "Install the local VlogCraft editor for this Windows user. The editor uses WebView2 when you launch it.");
                Card("Installation folder", install.Location);
                desktop = new CheckBox
                {
                    Text = "Create a desktop shortcut", AccessibleName = "Create a desktop shortcut",
                    AutoSize = true, Checked = true, Margin = Gap(9), ForeColor = Palette.Text,
                };
                body.Controls.Add(desktop);
                Notices();
                var back = AddAction("Cancel", false, 0, Close);
                var primary = AddAction("Install", true, 1, async () => await Execute("install"), true);
                footer.Controls.SetChildIndex(primary, 0);
                Default(primary, back);
                return;
            }

            int order = new Version(install.Build.msiVersion).CompareTo(new Version(current.RegisteredVersion));
            bool matching = current.Product == install.Build.productCode && current.Commit == install.Build.commit;
            Page("Maintain this installation", order > 0 ? "A newer build is available in this Setup package." :
                matching ? "This Setup matches the installed build." :
                order < 0 ? "The installed build is newer. Setup does not offer a downgrade." :
                "A different package uses this build number. Open the exact Setup that matches the installed build.");
            Card("Installed", current.DisplayVersion, install.Location);
            if (order > 0) Card("Proposed update", install.Build.DisplayVersion);
            var close = AddAction("Close", false, 0, Close);
            var remove = AddAction("Uninstall…", false, 1, ConfirmRemoval);
            ActionButton next = null;
            if (order > 0 && install.Package != null)
                next = AddAction("Update", true, 2, async () => await Execute("update"), true);
            if (matching && install.Package != null)
                next = AddAction("Repair", true, 2, async () => await Execute("repair"), true);
            if (next != null) footer.Controls.SetChildIndex(next, 0);
            footer.Controls.SetChildIndex(remove, next == null ? 0 : 1);
            Default(next ?? close, close);
        }

        private void ConfirmRemoval()
        {
            Page("Uninstall " + install.Build.name + "?",
                "Windows Installer removes this installation and its Start menu and desktop shortcuts.");
            Card("Installed", current.DisplayVersion, install.ChannelLabel + " channel");
            Card("Your files are kept",
                "Projects, original and copied media, recovery data, settings, presets and camera profiles stay on this PC.");
            var safe = AddAction("Cancel", false, 0, handoff == null ? (Action)Welcome : CancelHandoff);
            var remove = AddAction("Uninstall", true, 1, async () => await Execute("uninstall"), true);
            footer.Controls.SetChildIndex(remove, 0);
            Default(safe, safe);
            safe.Focus();
        }

        private void CancelHandoff()
        {
            ExitCode = Installation.Cancelled;
            Page("Uninstall cancelled", "The installed build and its files were kept.");
            RestartOrClose(true);
        }

        private async Task Execute(string operation)
        {
            if (running) return;
            action = operation;
            bool shortcut = desktop != null && !desktop.IsDisposed && desktop.Checked;
            running = cancellable = true;
            cancellation = new CancellationTokenSource();
            string title = operation == "install" ? "Installing Studio" :
                operation == "uninstall" ? "Uninstalling Studio" : operation == "repair" ? "Repairing Studio" : "Updating Studio";
            Page(title, install.Build.name + " · " + install.ChannelLabel + " channel");
            if (operation == "update")
            {
                Card("Installed → proposed", current.DisplayVersion, install.Build.DisplayVersion);
                if (handoff != null && !String.IsNullOrWhiteSpace(handoff.Notes)) Card("Release notes", handoff.Notes);
            }
            stage = Paragraph(handoff != null ? "Waiting for Studio to close…" : "Preparing Windows Installer…");
            stage.AccessibleName = "Current installer stage";
            track = new ProgressTrack { Margin = Gap(4) };
            body.Controls.Add(track);
            cancel = AddAction("Cancel", false, 0, RequestCancellation);
            Default(null, cancel);
            FitBody();
            heartbeat.Start();

            var result = await Task.Run(() => install.Run(operation, current, shortcut, handoff, ReceiveProgress, cancellation.Token));
            heartbeat.Stop();
            running = cancellable = false;
            pending = null;
            cancellation.Dispose();
            cancellation = null;
            ExitCode = result.Code == 0 && !result.Verified ? 1603 : result.Code < 0 ? 1603 : result.Code;
            if (result.Code == 0 && result.Verified) Complete(operation, result);
            else if (result.Code == Installation.Cancelled && result.Verified)
            {
                Page("Operation cancelled", result.Summary);
                Details(result.Detail, result.Log);
                if (handoff != null) RestartOrClose(result.PreviousUsable);
                else Default(AddAction("Return to Setup", true, 0, Welcome), AddAction("Close", false, 1, Close));
            }
            else if (result.Code == Installation.RebootRequired || result.Code == 1641)
            {
                Page("Windows restart required", result.Summary);
                Details(result.Detail, result.Log);
                Default(AddAction("Done", true, 0, Close), null);
            }
            else Failure(result.Summary, result.Detail, result.Log, result.PreviousUsable);
        }

        private void Complete(string operation, TransactionResult result)
        {
            bool removed = operation == "uninstall";
            string heading = removed ? "Uninstall complete" :
                operation == "update" ? "Update complete" : operation == "repair" ? "Repair complete" : "Installation complete";
            Page(heading, removed ?
                "Windows Installer removed " + install.Build.name + ". Your projects, media and preferences remain on this PC." :
                "Windows Installer verified the build and its shortcuts.", Palette.Success);
            if (!removed) Card("Installed", install.Build.DisplayVersion);
            if (handoff != null && handoff.Action == "update" && install.CanLaunch)
            {
                try
                {
                    install.Launch(handoff.Project);
                    Paragraph("Studio opened the previous project.");
                    updateFinished = true;
                }
                catch (Exception error) { Paragraph("Studio is installed. Open it from the Start menu. " + error.Message); }
            }
            Details(result.Detail, result.Log);
            RestartOrClose(!removed && !updateFinished);
        }

        private void Failure(string summary, string diagnostic, string log, bool canReopen = false)
        {
            if (ExitCode == Installation.Cancelled) ExitCode = 1603;
            Page("Setup needs attention", summary, Palette.Danger);
            Details(diagnostic, log);
            if (handoff != null)
            {
                RestartOrClose(canReopen);
                if (action != null) AddAction("Retry", false, 2, async () => await Execute(action));
            }
            else
            {
                var close = AddAction("Close", false, 0, Close);
                var retry = install != null && startupError == null ? AddAction("Review Setup", true, 1, async () => await Inspect()) : close;
                if (retry != close) footer.Controls.SetChildIndex(retry, 0);
                Default(retry, close);
            }
        }

        private void RestartOrClose(bool canReopen)
        {
            relaunchAvailable = canReopen && install.CanLaunch;
            var done = AddAction("Done", !relaunchAvailable, 0, Close);
            if (canReopen && !relaunchAvailable) Paragraph("Open Studio from the Start menu under your normal Windows permissions.");
            if (!relaunchAvailable)
            {
                Default(done, null);
                return;
            }
            var launch = AddAction("Launch Studio", true, 1, () =>
            {
                try { install.Launch(handoff == null ? null : handoff.Project); Close(); }
                catch (Exception error) { Paragraph(error.Message); FitBody(); }
            }, true);
            footer.Controls.SetChildIndex(launch, 0);
            Default(launch, done);
        }

        private sealed class TaskProgress
        {
            internal string Text;
            internal int? Percent;
            internal bool Cancellable;
        }

        private void ReceiveProgress(string text, int? percent, bool canCancel)
        {
            Interlocked.Exchange(ref pending, new TaskProgress { Text = text, Percent = percent, Cancellable = canCancel });
        }

        private void PresentProgress()
        {
            var next = Interlocked.Exchange(ref pending, null);
            if (next == null || !running) return;
            cancellable = next.Cancellable && !cancellation.IsCancellationRequested;
            cancel.Enabled = cancellable;
            var suffix = cancellation.IsCancellationRequested ? "\r\nCancellation requested. Wait for Windows Installer to finish." :
                !cancellable ? "\r\nCancellation is unavailable at this stage." : "";
            string value = next.Text + (next.Percent.HasValue ? "  " + next.Percent.Value + "%" : "") + suffix;
            if (stage.Text != value) stage.Text = value;
            track.Percent = next.Percent;
        }

        private void RequestCancellation()
        {
            if (!running || !cancellable) return;
            cancellable = false;
            cancel.Enabled = false;
            cancellation.Cancel();
            stage.Text = "Cancellation requested. Wait for Windows Installer to finish.";
        }

        private void GuardClose(object sender, FormClosingEventArgs e)
        {
            if (!running) return;
            e.Cancel = true;
            if (cancellable) RequestCancellation();
        }

        private void Page(string title, string summary, Color? color = null)
        {
            SuspendLayout();
            Clear(body);
            Clear(footer);
            AcceptButton = CancelButton = null;
            var header = MakeLabel(title, heading, Palette.Text);
            header.AccessibleName = title;
            body.Controls.Add(header);
            var p = Paragraph(summary, color ?? Palette.Detail);
            p.Margin = Gap(0);
            scroll.AutoScrollPosition = Point.Empty;
            FitBody();
            ResumeLayout(true);
        }

        private static void Clear(Control control)
        {
            while (control.Controls.Count != 0) control.Controls[0].Dispose();
        }

        private Label Paragraph(string value, Color? color = null)
        {
            var label = MakeLabel(value, regular, color ?? Palette.Text);
            label.Margin = Gap(8);
            body.Controls.Add(label);
            FitBody();
            return label;
        }

        private void Card(string title, params string[] lines)
        {
            var box = new FlowLayoutPanel
            {
                FlowDirection = FlowDirection.TopDown, WrapContents = false, Padding = new Padding(11, 8, 11, 8),
                AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = Gap(10), BackColor = Palette.Panel,
                BorderStyle = BorderStyle.FixedSingle,
            };
            box.Controls.Add(MakeLabel(title, small, Palette.Accent == SystemColors.Highlight ? Palette.Text : Palette.Accent));
            foreach (string line in lines) box.Controls.Add(MakeLabel(line, regular, Palette.Text));
            body.Controls.Add(box);
            FitBody();
        }

        private void Notices()
        {
            var license = AddTextPanel("License and notices", null);
            using (var rtf = Resources("setup.notice")) license.LoadFile(rtf, RichTextBoxStreamType.RichText);
            license.SelectAll();
            license.SelectionBackColor = Palette.Panel;
            license.SelectionColor = Palette.Text;
            license.Select(0, 0);
            string text;
            using (var stream = Resources("setup.third-party"))
            using (var reader = new StreamReader(stream)) text = reader.ReadToEnd();
            AddTextPanel("Third-party licenses", text);
        }

        private static Stream Resources(string name)
        {
            return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        }

        private void Details(string messages, string log)
        {
            if (String.IsNullOrWhiteSpace(messages) && String.IsNullOrWhiteSpace(log)) return;
            string text = "Windows Installer result " + ExitCode + ".";
            if (!String.IsNullOrWhiteSpace(messages)) text += "\r\n\r\n" + messages;
            if (!String.IsNullOrWhiteSpace(log)) text += "\r\n\r\nInstaller log\r\n" + log;
            AddTextPanel("Details", text);
            if (!String.IsNullOrWhiteSpace(log) && File.Exists(log))
            {
                var open = new ActionButton("Open installer log", false, body.Controls.Count) { Margin = Gap(7) };
                open.Click += delegate
                {
                    try { using (Process.Start(new ProcessStartInfo(log) { UseShellExecute = true })) { } }
                    catch (Exception error) { Paragraph(error.Message); }
                };
                body.Controls.Add(open);
            }
        }

        private RichTextBox AddTextPanel(string title, string text)
        {
            var toggle = new ActionButton(title + "…", false, body.Controls.Count) { Margin = Gap(6) };
            var panel = new RichTextBox
            {
                Text = text ?? "", Height = 134, Margin = Gap(5),
                ReadOnly = true, DetectUrls = false, BackColor = Palette.Panel, ForeColor = Palette.Text,
                BorderStyle = BorderStyle.FixedSingle, ScrollBars = RichTextBoxScrollBars.Vertical,
                AccessibleName = title, Visible = false, TabIndex = body.Controls.Count + 1,
            };
            panel.HandleCreated += delegate { if (!Palette.HighContrast) SetWindowTheme(panel.Handle, "DarkMode_Explorer", null); };
            toggle.Click += delegate
            {
                panel.Visible = !panel.Visible;
                toggle.Text = (panel.Visible ? "Hide " : "") + title + (panel.Visible ? "" : "…");
                toggle.AccessibleName = toggle.Text;
                if (panel.Visible) scroll.ScrollControlIntoView(toggle);
            };
            body.Controls.Add(toggle);
            body.Controls.Add(panel);
            FitBody();
            return panel;
        }

        private ActionButton AddAction(string label, bool primary, int tab, Action handler, bool initiallyEnabled = true)
        {
            var button = new ActionButton(label, primary, tab) { Enabled = initiallyEnabled };
            button.Click += delegate { handler(); };
            footer.Controls.Add(button);
            return button;
        }

        private void Default(ActionButton primary, ActionButton secondary)
        {
            AcceptButton = primary;
            CancelButton = secondary;
            // A CancelButton with DialogResult.Cancel can close a modal Form.
            if (secondary != null) secondary.DialogResult = DialogResult.None;
        }

        private static Label MakeLabel(string value, Font font, Color color)
        {
            return new Label { Text = value, ForeColor = color, Font = font, AutoSize = true,
                UseMnemonic = false, Margin = new Padding(0, 0, 0, 2), TabStop = false };
        }

        private static Padding Gap(int top) { return new Padding(0, top, 0, 0); }

        private void FitBody()
        {
            if (body == null || scroll == null) return;
            int brandWidth = Math.Max(135, masthead.ClientSize.Width - masthead.Padding.Horizontal -
                (int)masthead.ColumnStyles[0].Width - 14);
            productTitle.MaximumSize = new Size(brandWidth, 0);
            if (productVersion != null) productVersion.MaximumSize = new Size(brandWidth, 0);
            int width = Math.Max(150, scroll.ClientSize.Width - body.Padding.Horizontal - SystemInformation.VerticalScrollBarWidth - 2);
            foreach (Control child in body.Controls)
            {
                if (child is Label) child.MaximumSize = new Size(width, 0);
                else if (child is ProgressTrack || child is RichTextBox) child.Width = width;
                else if (child is FlowLayoutPanel)
                {
                    child.MinimumSize = new Size(width, 0);
                    child.MaximumSize = new Size(width, 0);
                    foreach (Control part in child.Controls)
                        part.MaximumSize = new Size(width - child.Padding.Horizontal - 8, 0);
                }
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (heartbeat != null) heartbeat.Dispose();
                if (logo != null) logo.Dispose();
                heading.Dispose();
                brand.Dispose();
                small.Dispose();
                regular.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
