// Sends a real OLE FileDrop to one visible owned editor without clicking another window.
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
    [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left,Top,Right,Bottom; }
    [STAThread] static int Main(string[] args) {
        SetThreadDpiAwarenessContext(new IntPtr(-4));
        var window=new IntPtr(long.Parse(args[0],CultureInfo.InvariantCulture));
        RECT rect;
        if(!GetClientRect(window,out rect)) return 2;
        var target=new Point((int)(double.Parse(args[1],CultureInfo.InvariantCulture)*rect.Right),
                             (int)(double.Parse(args[2],CultureInfo.InvariantCulture)*rect.Bottom));
        if(!ClientToScreen(window,ref target)||GetAncestor(WindowFromPoint(target),2)!=window) return 3;
        var previous=Cursor.Position;
        using(var sender=new Control())
        using(var timer=new Timer()) {
            var handle=sender.Handle;
            var data=new DataObject();data.SetData(DataFormats.FileDrop,new string[]{args[3]});
            var elapsed=Stopwatch.StartNew();
            bool moved=false, released=false;
            Func<bool> safe=()=>Math.Abs(Cursor.Position.X-target.X)<=2&&Math.Abs(Cursor.Position.Y-target.Y)<=2
                                     &&GetAncestor(WindowFromPoint(Cursor.Position),2)==window;
            sender.QueryContinueDrag+=(s,e)=>{
                if(e.EscapePressed||!safe()||elapsed.ElapsedMilliseconds>3500) e.Action=DragAction.Cancel;
                else if(moved&&elapsed.ElapsedMilliseconds>=350) { e.Action=DragAction.Drop;released=true; }
                else e.Action=DragAction.Continue;
            };
            timer.Interval=35;timer.Tick+=(s,e)=>{
                if(!safe())return;
                Cursor.Position=new Point(target.X+(moved?0:1),target.Y);
                moved=!moved;
            };
            try {
                Cursor.Position=target;timer.Start();
                var result=sender.DoDragDrop(data,DragDropEffects.Copy|DragDropEffects.Link);
                Console.WriteLine("OLE completed; drop requested="+released+" effect="+result);
                return released?0:4;
            } finally { timer.Stop();if(safe())Cursor.Position=previous; }
        }
    }
}
