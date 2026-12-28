// Build with the Windows .NET Framework C# compiler, v4.0.30319.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Freefall")]
[assembly: AssemblyDescription("Freefall Windows Desktop")]
[assembly: AssemblyProduct("Freefall")]
[assembly: AssemblyVersion("0.3.0.0")]

internal static class Launcher
{
    private static string Quote(string path)
    {
        // Windows paths cannot contain double quotes. Escape trailing slashes
        // before the closing quote (also handles installation at a drive root).
        int slashes = path.Length - path.TrimEnd('\\').Length;
        return "\"" + path + new string('\\', slashes) + "\"";
    }

    [STAThread]
    private static int Main(string[] args)
    {
        bool check = args.Length == 1 && args[0] == "--check";
        bool tray = args.Length == 1 && args[0] == "--tray";
        bool demo = args.Length == 1 && args[0] == "--demo";
        if (args.Length > 0 && !check && !tray && !demo) return 64;
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string python = Path.Combine(root, ".venv", "Scripts", "pythonw.exe");
        if (!File.Exists(python) || !File.Exists(Path.Combine(root, "src", "freefall", "desktop", "app.py")))
        {
            if (!check) MessageBox.Show("请将 Freefall 解压到独立目录，并检查运行环境和主程序是否完整。",
                                       "Freefall", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 2;
        }
        string command;
        if (check)
        {
            command = "-c \"import sys,pathlib,win32api,win32crypt,sounddevice,tomlkit,PySide6.QtWidgets;"
                + "import freefall.desktop.app as a,freefall.desktop.worker as w;"
                + "p=pathlib.Path(sys.argv[1]).resolve();"
                + "sys.exit(0 if all(pathlib.Path(m.__file__).resolve().parents[3]==p for m in (a,w)) else 3)\" ";
        }
        else command = "-m freefall.desktop.app --root ";
        ProcessStartInfo info = new ProcessStartInfo();
        info.FileName = python;
        info.Arguments = "-I -B -X utf8 " + command + Quote(root) + (tray ? " --tray" : "") + (demo ? " --demo" : "");
        info.WorkingDirectory = root;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        try
        {
            using (Process child = Process.Start(info))
            {
                if (child == null) return 4;
                if (!check) return 0;
                if (!child.WaitForExit(30000))
                {
                    child.Kill();
                    return 5;
                }
                return child.ExitCode;
            }
        }
        catch (Exception ex)
        {
            if (!check) MessageBox.Show("无法启动 Freefall。\n" + ex.Message,
                                       "Freefall", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 4;
        }
    }
}
