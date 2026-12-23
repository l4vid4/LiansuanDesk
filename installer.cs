using System;
using System.IO;
using System.IO.Compression;
using System.Drawing;
using System.Windows.Forms;
using System.Security.Cryptography;
using System.Diagnostics;
using System.ComponentModel;
using System.Linq;
using System.Reflection;
using System.Collections.Generic;
using System.Text.RegularExpressions;

// Present only the embedded ZIP to ZipArchive. It seeks relative to the archive,
// not the start of the EXE. No copy is made on the system drive.
sealed class Payload : Stream {
    readonly FileStream file;
    readonly long start, length;
    readonly byte[] expected;
    public Payload() {
        file = File.OpenRead(typeof(Setup).Assembly.Location);
        try {
            if (file.Length < 40) throw new InvalidDataException("安装包不完整。");
            file.Seek(-40, SeekOrigin.End);
            using (var r = new BinaryReader(file, System.Text.Encoding.UTF8, true)) {
                length = r.ReadInt64();
                expected = r.ReadBytes(32);
            }
            if (length <= 0 || length > file.Length - 40) throw new InvalidDataException("安装包不完整。");
            start = file.Length - 40 - length;
            Position = 0;
        } catch { file.Dispose(); throw; }
    }
    public void Verify() {
        Position = 0;
        using (var sha = SHA256.Create())
            if (!sha.ComputeHash(this).SequenceEqual(expected)) throw new InvalidDataException("安装包校验失败，请重新复制安装程序。");
        Position = 0;
    }
    public override int Read(byte[] data,int offset,int count) {
        return file.Read(data,offset,(int)Math.Min(count,Length-Position));
    }
    public override long Length { get {return length;} }
    public override long Position {
        get {return file.Position-start;}
        set {if (value<0 || value>length) throw new IOException("安装包位置无效。");file.Position=start+value;}
    }
    public override long Seek(long delta,SeekOrigin origin) {
        Position = checked((origin==SeekOrigin.Begin?0:origin==SeekOrigin.End?Length:Position)+delta);
        return Position;
    }
    public override bool CanRead {get{return true;}}
    public override bool CanSeek {get{return true;}}
    public override bool CanWrite {get{return false;}}
    public override void Flush() {}
    public override void SetLength(long n) {throw new NotSupportedException();}
    public override void Write(byte[] b,int off,int count) {throw new NotSupportedException();}
    protected override void Dispose(bool disposing) {if(disposing)file.Dispose(); base.Dispose(disposing);}
}

class Setup : Form {
    static readonly string DefaultFolder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"Programs\LiansuanDesk");
    static readonly Color Ink=Color.FromArgb(17,45,56), Muted=Color.FromArgb(83,105,116),
        Green=Color.FromArgb(8,124,114), Red=Color.FromArgb(164,65,35);
    const double GiB=1073741824.0;
    TextBox folder=new TextBox {Name="folder",Font=new Font("Microsoft YaHei UI",10.5f)};
    Button browse=new Button {Text="浏览…",Name="browse"};
    Button reset=new Button {Text="恢复默认",Name="reset"};
    Button action=new Button {Text="开始安装",Name="action"};
    CheckBox shortcut=new CheckBox {Text="创建桌面快捷方式",Checked=true,Name="shortcut"};
    ProgressBar progress=new ProgressBar();
    Label hint, space, status;
    long bytes;
    int longest;
    bool running,complete;
    string target;
    Label Caption(string text,int x,int y,int w,int h,Color color,float size=10,bool bold=false){
        var l=new Label {Text=text,UseMnemonic=false,AutoEllipsis=true,ForeColor=color,
            Font=new Font("Microsoft YaHei UI",size,bold?FontStyle.Bold:FontStyle.Regular),TextAlign=ContentAlignment.MiddleLeft};
        l.SetBounds(x,y,w,h);Controls.Add(l);return l;
    }
    void AddButton(Button b,int x,int y,int w,int h,bool primary=false){
        b.SetBounds(x,y,w,h);b.FlatStyle=FlatStyle.Flat;
        b.BackColor=primary?Green:Color.White;b.ForeColor=primary?Color.White:Green;
        b.FlatAppearance.BorderColor=primary?Green:Color.FromArgb(182,205,207);
        b.FlatAppearance.MouseOverBackColor=primary?Color.FromArgb(6,104,96):Color.FromArgb(228,245,241);
        b.Cursor=Cursors.Hand;Controls.Add(b);
    }
    public Setup(){
        using(var payload=new Payload())
        using(var zip=new ZipArchive(payload,ZipArchiveMode.Read)){
            bytes=zip.Entries.Sum(e=>e.Length);
            longest=zip.Entries.Max(e=>e.FullName.Length);
        }
        Text="联算台  ·  安装程序";Icon=Icon.ExtractAssociatedIcon(typeof(Setup).Assembly.Location);
        AutoScaleDimensions = new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
        Font=new Font("Microsoft YaHei UI",10);ClientSize=new Size(636,405);
        FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;ForeColor=Ink;
        StartPosition=FormStartPosition.CenterScreen;BackColor=Color.White;
        var logo=new PictureBox {Image=Icon.ToBitmap(),SizeMode=PictureBoxSizeMode.Zoom};
        logo.SetBounds(30,27,39,39);Controls.Add(logo);
        Caption("安装联算台",80,18,490,46,Ink,17,true);
        Caption("包含调度主机、算力节点和 llama.cpp。模型文件可在启动后单独选择。",29,76,580,29,Muted);
        Caption("安装位置",29,119,335,31,Ink,11,true);
        AddButton(reset,508,119,96,29);reset.FlatAppearance.BorderSize=0;
        folder.SetBounds(32,161,463,32);folder.AccessibleName="安装位置";folder.TabIndex=0;
        folder.AutoCompleteSource=AutoCompleteSource.FileSystemDirectories;
        folder.AutoCompleteMode=AutoCompleteMode.Suggest;
        Controls.Add(folder);AddButton(browse,504,156,100,36);browse.TabIndex=1;reset.TabIndex=2;
        hint=Caption("",29,196,580,27,Muted,9.5f);hint.Name="hint";
        space=Caption("",29,226,580,26,Muted,9.5f);space.Name="space";
        shortcut.SetBounds(32,264,375,29);shortcut.TabIndex=3;Controls.Add(shortcut);
        progress.SetBounds(32,306,572,7);Controls.Add(progress);
        status=Caption("",29,332,409,49,Muted,9.5f);status.Name="status";
        AddButton(action,451,334,153,45,true);action.TabIndex=4;AcceptButton=action;
        browse.Click+=(s,e)=>Browse();
        reset.Click+=(s,e)=>{folder.Text=DefaultFolder;folder.Focus();folder.SelectAll();};
        folder.TextChanged+=(s,e)=>RefreshPath();folder.Text=DefaultFolder;
        action.Click+=(s,e)=>Install();
        FormClosing+=(s,e)=>{e.Cancel=running;};
    }
    static string NormalPath(string input){
        string raw=Environment.ExpandEnvironmentVariables(input.Trim().Trim('"')).Replace('/','\\');
        if(!Regex.IsMatch(raw,@"^[A-Za-z]:\\"))throw new ArgumentException(@"请填写完整的本机路径，例如 D:\联算台");
        foreach(string part in raw.Substring(3).Split('\\')){
            if(part.Length==0)continue;
            if(part.IndexOfAny(Path.GetInvalidFileNameChars())>=0 || part.EndsWith(" ") || part.EndsWith(".") ||
               Regex.IsMatch(part,@"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)",RegexOptions.IgnoreCase))
               throw new ArgumentException("路径中有无效的文件夹名，请修改后重试。");
        }
        var path=Path.GetFullPath(raw);
        if(path.TrimEnd('\\').Length==2)return Path.Combine(Path.GetPathRoot(path),"联算台");
        return path.TrimEnd('\\');
    }
    static bool Occupied(string path){
        return Directory.Exists(path)&&Directory.EnumerateFileSystemEntries(path).Any();
    }
    static string ChosenFolder(string path){
        var dest=NormalPath(path);
        if(Occupied(dest)&&!File.Exists(Path.Combine(dest,"联算台.exe"))&&
           !Path.GetFileName(dest).Equals("联算台",StringComparison.OrdinalIgnoreCase))
            return Path.Combine(dest,"联算台");
        return dest;
    }
    void Browse(){
        using(var dialog=new FolderBrowserDialog()){
            dialog.Description="请选择安装文件夹。选择磁盘或已有文件的父目录时，将使用联算台子目录。";
            dialog.ShowNewFolderButton=true;
            try{
                var p=NormalPath(folder.Text);
                while(!String.IsNullOrEmpty(p)&&!Directory.Exists(p))p=Path.GetDirectoryName(p);
                if(!String.IsNullOrEmpty(p))dialog.SelectedPath=p;
            }catch(Exception){}
            if(dialog.ShowDialog(this)!=DialogResult.OK)return;
            try{folder.Text=ChosenFolder(dialog.SelectedPath);RefreshPath();folder.Select(folder.Text.Length,0);folder.ScrollToCaret();}
            catch(Exception e){MessageBox.Show(this,e.Message,"无法选择该目录");}
        }
    }
    static string SizeText(long n){return (n/GiB).ToString("0.00")+" GiB";}
    bool RefreshPath(){
        if(running||complete)return false;
        action.Enabled=false;target=null;
        hint.ForeColor=Muted;status.ForeColor=Muted;status.Text="仅为当前用户安装";
        space.Text="程序占用约 "+SizeText(bytes);
        try{
            string path=NormalPath(folder.Text);
            var drive=new DriveInfo(Path.GetPathRoot(path));
            if(!drive.IsReady)throw new IOException("所选磁盘不可用，请检查盘符。");
            long free=drive.AvailableFreeSpace;
            space.Text+="     ·     "+drive.Name.Substring(0,2)+" 盘可用 "+SizeText(free);
            if(path.Length+1+longest>=260)throw new IOException("目录层级过深，请选择较短的路径。");
            if(File.Exists(path))throw new IOException("该位置已有同名文件，请更换路径。");
            if(Occupied(path))throw new IOException(File.Exists(Path.Combine(path,"联算台.exe"))?
                "此处已安装联算台。可选择新位置，保留原安装。":"该目录已有文件，请选择空目录或在路径末尾加上 \\联算台。");
            if(free<bytes)throw new IOException("此盘可用空间不足，请选择其他磁盘。");
            if(!String.Equals(path,folder.Text.Trim().Trim('"').TrimEnd('\\'),StringComparison.OrdinalIgnoreCase))hint.Text="实际安装位置  "+path;
            else hint.Text=Directory.Exists(path)?"将使用这个空文件夹。":"安装时将自动创建此文件夹。";
            target=path;action.Enabled=true;return true;
        }catch(Exception e){
            hint.Text=e.Message;hint.ForeColor=Red;status.Text="请选择可用的安装位置";return false;
        }
    }

    static void Unpack(string dst,Action<int> update){
        if(File.Exists(dst)||Occupied(dst))throw new IOException("所选目录已被占用，请更换位置。");
        var createdFiles=new List<string>();
        var createdDirs=new List<string>();
        try{
            using(var payload=new Payload()){
                payload.Verify();update(15);
                using(var zip=new ZipArchive(payload,ZipArchiveMode.Read)){
                    long total=zip.Entries.Sum(e=>e.Length),done=0;
                    if(new DriveInfo(Path.GetPathRoot(dst)).AvailableFreeSpace<total)
                        throw new IOException("磁盘空间不足。");
                    if(Occupied(dst))throw new IOException("该目录中已有文件。");
                    if(!Directory.Exists(dst)){Directory.CreateDirectory(dst);createdDirs.Add(dst);}
                    foreach(var entry in zip.Entries){
                        var file=Path.GetFullPath(Path.Combine(dst,entry.FullName));
                        if(!file.StartsWith(dst+"\\",StringComparison.OrdinalIgnoreCase) || entry.FullName.Contains(":"))
                            throw new InvalidDataException("安装包中的路径无效。");
                        string parent=Path.GetDirectoryName(file);
                        if(!Directory.Exists(parent)){
                            var pending=new Stack<string>();
                            for(string d=parent;d!=dst&&!Directory.Exists(d);d=Path.GetDirectoryName(d))pending.Push(d);
                            while(pending.Count>0){
                                string dir=pending.Pop();Directory.CreateDirectory(dir);createdDirs.Add(dir);
                            }
                        }
                        using(var input=entry.Open())
                        using(var output=new FileStream(file,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                            createdFiles.Add(file);
                            input.CopyTo(output);
                            if(output.Length!=entry.Length)throw new InvalidDataException("文件解压不完整。");
                        }
                        done+=entry.Length;update(15+(int)(85*done/total));
                    }
                }
            }
        }catch{
            // Roll back only files created in this attempt, never remove a pre-existing folder.
            foreach(string f in createdFiles)try{File.Delete(f);}catch(IOException){}catch(UnauthorizedAccessException){}
            createdDirs.Reverse();
            foreach(string d in createdDirs)try{Directory.Delete(d,false);}catch(IOException){}catch(UnauthorizedAccessException){}
            throw;
        }
    }
    string Link(){
        string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        string name="联算台";
        for(int i=2;File.Exists(Path.Combine(desktop,name+".lnk"));i++)name="联算台 ("+i+")";
        string dest=Path.Combine(desktop,name+".lnk");
        Type shellType=Type.GetTypeFromProgID("WScript.Shell");
        object shell=Activator.CreateInstance(shellType);
        object obj=shellType.InvokeMember("CreateShortcut",BindingFlags.InvokeMethod,null,shell,new object[]{dest});
        obj.GetType().InvokeMember("TargetPath",BindingFlags.SetProperty,null,obj,new object[]{Path.Combine(target,"联算台.exe")});
        obj.GetType().InvokeMember("WorkingDirectory",BindingFlags.SetProperty,null,obj,new object[]{target});
        obj.GetType().InvokeMember("Save",BindingFlags.InvokeMethod,null,obj,null);
        return name;
    }
    void LockOptions(bool locked){
        folder.ReadOnly=locked;reset.Enabled=browse.Enabled=shortcut.Enabled=!locked;
    }
    void Install(){
        if(running)return;
        if(complete){
            try{
                Process.Start(new ProcessStartInfo(Path.Combine(target,"联算台.exe")){WorkingDirectory=target});
                Close();
            }catch(Exception e){MessageBox.Show(this,e.Message,"无法启动联算台");}
            return;
        }
        if(!RefreshPath())return;
        folder.Text=target;
        if(!RefreshPath())return;
        string dst=target;
        running=true;LockOptions(true);action.Enabled=false;action.Text="正在安装";
        progress.Value=0;status.Text="正在校验安装数据…";
        var task=new BackgroundWorker{WorkerReportsProgress=true};
        task.DoWork+=(s,e)=>Unpack(dst,n=>task.ReportProgress(n));
        task.ProgressChanged+=(s,e)=>{progress.Value=e.ProgressPercentage;status.Text="正在安装  "+progress.Value+"%";};
        task.RunWorkerCompleted+=(s,e)=>{
            running=false;
            if(e.Error!=null){
                LockOptions(false);action.Text="重新安装";progress.Value=0;RefreshPath();
                status.Text="安装未完成，可更换安装位置后重试。";status.ForeColor=Red;
                MessageBox.Show(this,e.Error is UnauthorizedAccessException?"所选目录没有写入权限，请换一个可写的文件夹。":e.Error.Message,"联算台");
                return;
            }
            complete=true;progress.Value=100;hint.Text="程序已安装到上方目录。";hint.ForeColor=Green;
            space.Text="程序占用约 "+SizeText(bytes);
            status.Text="安装完成";status.ForeColor=Green;
            if(shortcut.Checked)try{status.Text="桌面快捷方式已创建  ·  "+Link();}catch(Exception error){MessageBox.Show(this,"已完成安装，但无法创建快捷方式。\r\n"+error.Message);}
            action.Text="打开联算台";action.Enabled=true;action.Focus();
        };
        task.RunWorkerAsync();
    }
    [STAThread] static int Main(string[] args){
        if(args.Length==2&&args[0]=="--verify"){
            try{
                string dst=NormalPath(args[1]);
                if(Directory.Exists(dst)||File.Exists(dst))return 2;
                Unpack(dst,n=>{});return 0;
            }catch{return 3;}
        }
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        try{Application.Run(new Setup());return 0;}
        catch(Exception e){MessageBox.Show("无法启动安装程序。\r\n"+e.Message,"联算台");return 1;}
    }
}
