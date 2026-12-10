// Real OLE FileDrop from a short-lived native drag source to one owned editor.
using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal static class WindowsFileDrop {
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr window,out RECT rect);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr window,ref Point point);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr window,uint flag);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags,uint dx,uint dy,uint data,UIntPtr extra);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left,Top,Right,Bottom; }
    static IntPtr Root(Point at) { return GetAncestor(WindowFromPoint(at),2); }
    [STAThread] static int Main(string[] args) {
        AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
        AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        SetThreadDpiAwarenessContext(new IntPtr(-4));
        var window=new IntPtr(long.Parse(args[0],CultureInfo.InvariantCulture));RECT rect;
        if(!GetClientRect(window,out rect)) return 2;
        var target=new Point((int)(double.Parse(args[1],CultureInfo.InvariantCulture)*rect.Right),
                             (int)(double.Parse(args[2],CultureInfo.InvariantCulture)*rect.Bottom));
        if(!ClientToScreen(window,ref target)||Root(target)!=window||(GetAsyncKeyState(1)&0x8000)!=0) return 3;
        var previous=Cursor.Position;
        var origin=new Point(target.X+140,target.Y+60);
        if(Root(origin)!=window)return 3;
        using(var form=new Form())
        using(var timer=new Timer()) {
            form.FormBorderStyle=FormBorderStyle.None;form.StartPosition=FormStartPosition.Manual;
            form.Location=new Point(origin.X-50,origin.Y-17);form.ClientSize=new Size(100,34);
            form.ShowInTaskbar=false;form.TopMost=true;form.Text="Studio import test";
            form.BackColor=Color.Black;form.Paint+=(s,e)=>e.Graphics.DrawString("File drop test",form.Font,Brushes.White,7,9);
            var data=new DataObject();data.SetData(DataFormats.FileDrop,new string[]{args[3]});
            var elapsed=new Stopwatch();int stage=0;bool pressed=false,dropped=false,cancel=false;
            Action release=()=>{if(pressed){mouse_event(4,0,0,0,UIntPtr.Zero);pressed=false;}};
            form.QueryContinueDrag+=(s,e)=>{if(cancel||e.EscapePressed)e.Action=DragAction.Cancel;};
            form.MouseDown+=(s,e)=>{
                if(stage!=1||e.Button!=MouseButtons.Left)return;
                stage=2;elapsed.Restart();
                Console.WriteLine("Owned drag source pressed");
                DragDropEffects result;
                // OLE's modal pump need not dispatch a WinForms timer. Drive only the
                // two known physical points independently, and always balance the button.
                using(var movement=new System.Threading.Timer(o=>{
                    SetThreadDpiAwarenessContext(new IntPtr(-4));
                    if(!pressed || Cursor.Position!=origin || Root(target)!=window){cancel=true;release();return;}
                    Cursor.Position=target;
                    System.Threading.Thread.Sleep(350);
                    if(!pressed)return;
                    if(Cursor.Position==target && Root(target)==window)dropped=true;else cancel=true;
                    release();
                },null,150,System.Threading.Timeout.Infinite))
                try {result=form.DoDragDrop(data,DragDropEffects.Copy|DragDropEffects.Link);}
                catch(Exception error){Console.Error.WriteLine(error.GetType().Name+": "+error.Message);cancel=true;release();form.Close();return;}
                Console.WriteLine("OLE completed: "+result+", verified target release: "+dropped);form.Close();
            };
            Application.ThreadException+=(s,e)=>{Console.Error.WriteLine(e.Exception.GetType().Name);cancel=true;release();form.Close();};
            timer.Interval=35;timer.Tick+=(s,e)=>{
                if(stage==0){
                    if(Root(origin)!=form.Handle){cancel=true;form.Close();return;}
                    Cursor.Position=origin;
                    if(Root(Cursor.Position)!=form.Handle){cancel=true;form.Close();return;}
                    stage=1;pressed=true;mouse_event(2,0,0,0,UIntPtr.Zero);elapsed.Restart();
                } else if(stage!=2 && elapsed.ElapsedMilliseconds>4000){cancel=true;release();form.Close();}
            };
            form.Shown+=(s,e)=>timer.Start();
            using(var watchdog=new System.Threading.Timer(s=>{
                if(pressed){cancel=true;release();Console.Error.WriteLine("Released timed-out test drag");}
                try {form.BeginInvoke((Action)(()=>form.Close()));} catch(InvalidOperationException) {}
            },null,6500,System.Threading.Timeout.Infinite))
            try {Application.Run(form);return dropped&&!cancel?0:4;}
            finally {timer.Stop();release();if(Cursor.Position==target||Cursor.Position==origin)Cursor.Position=previous;}
        }
    }
}
