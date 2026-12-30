// Controlled Sandbox app. No scoring code or model instructions.
using System;
using System.IO;
using System.Drawing;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using System.Text.RegularExpressions;

class Desk : Form {
    const string Variant = "VARIANT";
    const string Identity = "LEASE";
    const string Store = @"C:\Users\Public\record.json";
    static JavaScriptSerializer json = new JavaScriptSerializer();
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool HideCaret(IntPtr window);
    int left, top;
    string expr = "";

    void Emit(params object[] evt) {
        File.AppendAllText(@"C:\Results\events",json.Serialize(evt)+"\n");
    }
    void Save(params object[] data) {
        File.WriteAllText(Store,json.Serialize(data));
    }
    void Page(string title) {
        Controls.Clear();
        left=(ClientSize.Width-480)/2;
        top=30;
        Add(new Label(),title);
    }
    T Add<T>(T widget,string text) where T:Control {
        widget.Text=text;
        widget.SetBounds(left,top,480,44);
        top+=49;
        Controls.Add(widget);
        return widget;
    }
    TextBox Field(string name,string initial) {
        Add(new Label(),name);
        var box = Add(new TextBox(),initial);
        box.GotFocus+=delegate{HideCaret(box.Handle);};
        return box;
    }
    void Btn(string name,Action action) {
        var button=Add(new Button(),name);
        button.Click+=delegate{action();};
    }
    void Home(string msg) {
        Page("Account");
        Btn("Preferences",Preferences);
        Add(new Label(),msg);
    }
    void Preferences() {
        Page("Preferences");
        var data = File.Exists(Store)?json.Deserialize<object[]>(File.ReadAllText(Store)):new object[]{"Cedar","Light",false};
        var name=Field("Display name",(string)data[0]);
        var dark=Add(new CheckBox(),"Dark theme");
        var notify=Add(new CheckBox(),"Notifications");
        dark.Checked=(string)data[1]=="Dark";
        notify.Checked=(bool)data[2];
        Btn("Save",delegate{
            string theme=dark.Checked?"Dark":"Light";
            Save(name.Text,theme,notify.Checked);
            Emit("save",name.Text,theme,notify.Checked);
            Home("Saved");
        });
        Btn("Cancel",delegate{Home("");});
        Emit("open",name.Text,dark.Checked?"Dark":"Light",notify.Checked);
    }
    void Editor() {
        Page("Notes");
        var name=Field("Document name","");
        var content=Field("Contents","");
        var status=Add(new Label(),"New document");
        Btn("Save",delegate{
            Save(name.Text,content.Text);
            Emit("save",name.Text,content.Text);
            status.Text="Saved";
        });
        Btn("New",delegate{
            name.Text=content.Text="";
            status.Text="New document";
            Emit("new",name.Text,content.Text);
        });
        Btn("Open",delegate{
            if(!File.Exists(Store)){status.Text="No document";return;}
            var data=json.Deserialize<string[]>(File.ReadAllText(Store));
            name.Text=data[0];content.Text=data[1];
            status.Text="Opened";
            Emit("open",name.Text,content.Text);
        });
    }
    void Press(string ch,string mode,Label display) {
        if(ch=="C")expr="";
        else if(ch=="="){
            var m=Regex.Match(expr,@"^(\d+)([+-])(\d+)$");
            expr=m.Success?(Int64.Parse(m.Groups[1].Value)+(m.Groups[2].Value=="+"?1:-1)*Int64.Parse(m.Groups[3].Value)).ToString():"Error";
        }else expr+=ch;
        display.Text=expr==""?"0":expr;
        Emit("calc",mode,ch,display.Text);
    }
    void Calculator() {
        Page("Calculator");
        var screen=Add(new Label(),"0");
        int i=0;
        foreach(char ch in "789-456+123C0="){
            var b=new Button(){Text=ch.ToString()};
            b.SetBounds(left+120*(i%4),top+72*(i/4),112,64);
            b.Click+=delegate(object sender,EventArgs args){Press(((Button)sender).Text,"mouse",screen);};
            Controls.Add(b);
            i++;
        }
        KeyPreview=true;
        KeyPress+=delegate(object sender,KeyPressEventArgs e){
            if("0123456789+-=".IndexOf(e.KeyChar)>=0){
                e.Handled=true;
                Press(e.KeyChar.ToString(),"keyboard",screen);
            }
        };
    }
    protected override void OnShown(EventArgs e) {
        base.OnShown(e);
        Bounds=Screen.PrimaryScreen.Bounds;
        Activate();
        File.WriteAllText(@"C:\Results\handle",Handle.ToInt64().ToString());
        Emit("start",Variant,Identity);
        if(Variant=="calculator")Calculator();
        else if(Variant=="preferences")Home("");
        else Editor();
    }
    [STAThread]
    static int Main(string[] args) {
        SetProcessDPIAware();
        if(args.Length>0) {
            try {
            var hwnd=Int64.Parse(File.ReadAllText(@"C:\Results\handle"));
            if(GetForegroundWindow().ToInt64()!=hwnd)return 2;
            var b=Screen.PrimaryScreen.Bounds;
            using(var image=new Bitmap(b.Width,b.Height)){
                using(var g=Graphics.FromImage(image))g.CopyFromScreen(b.Location,Point.Empty,b.Size);
                image.Save(@"C:\Results\screen.png",System.Drawing.Imaging.ImageFormat.Png);
            }
            return GetForegroundWindow().ToInt64()==hwnd?0:3;
            } catch(Exception e) {
                File.AppendAllText(@"C:\Results\capture-errors",e.GetType().Name+Environment.NewLine);
                return 4;
            }
        }
        Application.EnableVisualStyles();
        Application.Run(new Desk(){FormBorderStyle=FormBorderStyle.None,TopMost=true,Font=new Font("Segoe UI",16)});
        return 0;
    }
}
