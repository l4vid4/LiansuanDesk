using System;
using System.Drawing;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Management;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;

class GPUCheck : Form {
    static string sys=Environment.SystemDirectory;
    static string appName="联算台.exe";
    static string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"Programs\LiansuanDesk");
    TextBox report=new TextBox{Dock=DockStyle.Fill,ReadOnly=true,Multiline=true,ScrollBars=ScrollBars.Vertical,BackColor=Color.White};
    FlowLayoutPanel buttons=new FlowLayoutPanel{Dock=DockStyle.Top,Height=50};
    GPUCheck(){
        Text="联算台 · Windows 显卡诊断"; Width=830;Height=600;StartPosition=FormStartPosition.CenterScreen;
        Font=new Font("Microsoft YaHei UI",10);Padding=new Padding(14);
        Controls.Add(report);Controls.Add(buttons);
        Button pick=new Button{Text="选择联算台.exe",AutoSize=true}, copy=new Button{Text="复制报告",AutoSize=true},retry=new Button{Text="重新检测",AutoSize=true};
        buttons.Controls.AddRange(new Control[]{pick,retry,copy});
        pick.Click+=delegate{
            using(var d=new OpenFileDialog{Title="请选择已安装的联算台主程序",Filter="联算台|联算台.exe"}){
                if(d.ShowDialog()!=DialogResult.OK)return;
                root=Path.GetDirectoryName(d.FileName);Check();
            }
        };
        copy.Click+=delegate{try{Clipboard.SetText(report.Text);copy.Text="已复制";}catch{MessageBox.Show("请选中报告后按 Ctrl+C。");}};
        retry.Click+=delegate{copy.Text="复制报告";Check();};
        Shown+=delegate{Check();};
    }
    async void Check(){
        buttons.Enabled=false;report.Text="正在检查显示适配器、驱动和本机推理引擎。不会启动模型或上传报告。";
        try{string r=await Task.Run(()=>Diagnose(root));if(!IsDisposed)report.Text=r;}
        catch(Exception ex){if(!IsDisposed)report.Text=ex.Message;}
        finally{if(!IsDisposed)buttons.Enabled=true;}
    }
    static string Run(string path,string args,int timeout,string dir,bool engine){
        try{
            var i=new ProcessStartInfo(path,args){UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(path),CreateNoWindow=true,
                RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
            if(engine){
                i.EnvironmentVariables["PATH"]=String.Join(";",Path.Combine(dir,@"py\PySide6"),Path.Combine(dir,"py"),sys,Path.GetDirectoryName(sys));
                foreach(var k in i.EnvironmentVariables.Keys.Cast<string>().Where(n=>Regex.IsMatch(n,"^(LLAMA_|GGML_|HF_)",RegexOptions.IgnoreCase)).ToList())
                    i.EnvironmentVariables.Remove(k);
            }
            using(var p=Process.Start(i)){
                var a=p.StandardOutput.ReadToEndAsync();var b=p.StandardError.ReadToEndAsync();
                if(!p.WaitForExit(timeout)){p.Kill();return "命令超时";}
                return (a.Result+"\r\n"+b.Result).Trim()+"\r\n退出码 0x"+p.ExitCode.ToString("X8");
            }
        }catch(Exception e){return "命令失败 "+e.Message;}
    }
    static string Diagnose(string dir){
        var notes=new StringBuilder();var s=new StringBuilder();
        bool nv=false,ok=false,wmi=false,missing=false;
        s.AppendLine("【Windows 显示适配器】");
        try{
            using(var search=new ManagementObjectSearcher("SELECT Name,DriverVersion,ConfigManagerErrorCode,PNPDeviceID FROM Win32_VideoController"))
            using(var rows=search.Get()){
                foreach(ManagementObject o in rows){
                    var name=Convert.ToString(o["Name"]);string code=Convert.ToString(o["ConfigManagerErrorCode"]);
                    s.AppendLine(name+"  驱动 "+o["DriverVersion"]+"  设备状态码 "+code);
                    if(name.Contains("NVIDIA")||Convert.ToString(o["PNPDeviceID"]).Contains("VEN_10DE")){
                        nv=true;ok|=code=="0";
                    }
                    wmi=true;
                }
            }
        }catch(Exception){s.AppendLine("无法读取 WMI 显示适配器列表。");}
        string smi=Path.Combine(sys,"nvidia-smi.exe");
        if(!File.Exists(smi))smi=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),@"NVIDIA Corporation\NVSMI\nvidia-smi.exe");
        string data=File.Exists(smi)?Run(smi,"--query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits",9000,dir,false):"标准位置未找到 nvidia-smi.exe";
        s.AppendLine("\r\n【NVIDIA 型号 / 驱动 / 显存 MiB】").AppendLine(data);
        Match driver=Regex.Match(data,@",\s*(\d{3})\.\d+\s*,");
        bool masked=Environment.GetEnvironmentVariable("CUDA_VISIBLE_DEVICES")!=null;
        s.AppendLine("CUDA_VISIBLE_DEVICES "+(masked?"已设置（值已隐藏）":"未设置"));
        s.AppendLine("系统 nvcuda.dll "+(File.Exists(Path.Combine(sys,"nvcuda.dll"))?"存在":"未找到"));
        if(masked)notes.AppendLine("• 当前进程继承了 CUDA 设备可见性限制，请核对是否屏蔽了目标显卡。");
        string bin=Path.Combine(dir,"llama");
        string exe=Path.Combine(bin,"llama-server.exe");
        if(!File.Exists(Path.Combine(dir,appName))||!File.Exists(Path.Combine(dir,@"app\fabric.py"))){
            notes.AppendLine("• 未定位应用，请点击「选择联算台.exe」，选中受信任的已安装程序，再复制报告。");
        }else{
            s.AppendLine("\r\n【联算台 b13267 运行库】");
            foreach(string n in new[]{"llama-server.exe","ggml-rpc-server.exe","ggml-cuda.dll","cudart64_13.dll","cublas64_13.dll","cublasLt64_13.dll","vcruntime140.dll","vcruntime140_1.dll","msvcp140.dll"}){
                var f=new FileInfo(Path.Combine(bin,n));if(!f.Exists||f.Length==0){s.AppendLine("缺失或为空 "+n);missing=true;}
            }
            if(!missing)s.AppendLine("关键文件存在");
            else notes.AppendLine("• 关键文件缺失，请检查安全软件隔离记录，并从完整安装包恢复。");
            string output=File.Exists(exe)?Run(exe,"--list-devices",35000,dir,true):"找不到推理引擎";
            s.AppendLine("\r\n【llama-server --list-devices】").AppendLine(output);
            if(Regex.IsMatch(output,@"(?m)^\s*CUDA\d+:\s+.+?\s+\(\d+ MiB, \d+ MiB free\)")&&output.EndsWith("0x00000000")){
                notes.AppendLine("• 当前引擎可以枚举 CUDA。若应用仍为空，请完全退出并重新打开。若仅主机看不到，核对节点是否选了仅 CPU 共享。");
            }else if(driver.Success&&Int32.Parse(driver.Groups[1].Value)<580||output.IndexOf("insufficient",StringComparison.OrdinalIgnoreCase)>=0){
                notes.AppendLine("• 驱动可能不满足 CUDA 13 要求，请核对显卡型号和厂商提供的兼容驱动。");
            }else if(!nv&&wmi&&!driver.Success){
                notes.AppendLine("• Windows 未报告 NVIDIA 设备。当前版本仅能使用 NVIDIA CUDA。双显卡笔记本请检查独显是否已关闭。");
            }else if(nv&&!ok){
                notes.AppendLine("• Windows 报告 NVIDIA 设备状态异常，请在设备管理器查看该设备的错误码。");
            }else if(driver.Success){
                notes.AppendLine("• 驱动能枚举显卡，联算台未识别到可用 CUDA 设备。请对照引擎输出核对运行库、显卡架构和环境变量。");
            }else notes.AppendLine("• 未确认 CUDA 是否可用，请检查设备管理器和下方原始输出。");
        }
        string outputText="【检查结果】\r\n"+notes+"\r\n"+s;
        foreach(string redacted in new[]{dir,Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)})
            if(!String.IsNullOrEmpty(redacted))outputText=Regex.Replace(outputText,Regex.Escape(redacted),"<目录>",RegexOptions.IgnoreCase);
        return outputText;
    }
    [STAThread] static void Main(string[] args){
        if(args.Length==3&&args[0]=="--report"){File.WriteAllText(args[2],Diagnose(Path.GetFullPath(args[1])),Encoding.UTF8);return;}
        if(File.Exists(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,appName)))root=AppDomain.CurrentDomain.BaseDirectory;
        Application.EnableVisualStyles();Application.Run(new GPUCheck());
    }
}
