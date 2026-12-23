using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;
class Entry {
 [STAThread] static void Main() {
  try {
   string root=AppDomain.CurrentDomain.BaseDirectory;
   string script=Path.Combine(root,@"app\desktop.py");
   if(!File.Exists(script)||!File.Exists(Path.Combine(root,@"llama\ggml-rpc.dll"))) throw new Exception("运行文件缺失，请重新解压完整目录或使用安装程序。");
   var info=new ProcessStartInfo(Path.Combine(root,@"py\pythonw.exe"),"-B -X utf8 \""+script+"\"");
   info.WorkingDirectory=root;info.UseShellExecute=false;info.CreateNoWindow=true;
   foreach(string name in new[]{"QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH","QTWEBENGINE_CHROMIUM_FLAGS","QTWEBENGINE_DISABLE_SANDBOX","QTWEBENGINE_REMOTE_DEBUGGING","QTWEBENGINEPROCESS_PATH","QTWEBENGINE_RESOURCES_PATH","QTWEBENGINE_LOCALES_PATH","QML2_IMPORT_PATH","QT_QPA_PLATFORM"})info.EnvironmentVariables.Remove(name);
   info.EnvironmentVariables["PATH"]=Path.Combine(root,@"py\PySide6")+";"+Path.Combine(root,"py")+";"+Environment.SystemDirectory+";"+Environment.GetFolderPath(Environment.SpecialFolder.Windows);
   using(var p=Process.Start(info)) {if(p.WaitForExit(3000)&&p.ExitCode!=0)throw new Exception("窗口启动失败，错误码 "+p.ExitCode+"。请检查本机运行环境。");}
  }catch(Exception e){MessageBox.Show(e.Message,"联算台");}
 }
}
