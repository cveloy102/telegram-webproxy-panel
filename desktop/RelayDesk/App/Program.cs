using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Markup.Xaml;
using Avalonia.Styling;
using System.Text.Json;

namespace AutoTurnRelay;

public sealed partial class App : Application
{
    [STAThread]
    public static void Main(string[] args)
    {
        if(OperatingSystem.IsWindows() && Setup.Relaunch(args))return;
        AppBuilder.Configure<App>().UsePlatformDetect().StartWithClassicDesktopLifetime(args);
    }
    public override void Initialize()=>AvaloniaXamlLoader.Load(this);
    public override void OnFrameworkInitializationCompleted()
    {
        if(ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
        {
            var args=desktop.Args??[];
            if(OperatingSystem.IsWindows() && (args.Contains("--setup") || args.Contains("--remove-ui") ||
               Path.GetFileNameWithoutExtension(Environment.ProcessPath)!.Contains("setup",StringComparison.OrdinalIgnoreCase)))
                desktop.MainWindow=new Setup(args.Contains("--remove-ui"));
            else desktop.MainWindow=new MainWindow();
        }
        base.OnFrameworkInitializationCompleted();
    }
}

internal record LogItem(DateTime When,string Title,string Detail);
internal class Settings
{
    // On macOS LocalApplicationData is the native user Library/Application Support folder.
    // A fully qualified override isolates bundle smoke tests from the user's saved host pins.
    public static string Folder
    {
        get
        {
            if(OperatingSystem.IsMacOS()){
                var isolated=Environment.GetEnvironmentVariable("AUTOTURN_RELAY_SETTINGS_DIR");
                if(!string.IsNullOrEmpty(isolated) && Path.IsPathFullyQualified(isolated))return isolated;
                var support=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData,Environment.SpecialFolderOption.DoNotVerify);
                if(!Path.IsPathFullyQualified(support))throw new IOException("Не удалось определить папку Application Support.");
                return Path.Combine(support,"AutoTurnRelay");
            }
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"AutoTurnRelay");
        }
    }
    const UnixFileMode PrivateFile=UnixFileMode.UserRead|UnixFileMode.UserWrite;
    public bool Light{get;set;}
    public bool Remember{get;set;}
    public bool History{get;set;}=true;
    public string[][] Addresses{get;set;}=[];
    public Dictionary<string,string> Pins{get;set;}=[];
    public List<LogItem> Log{get;set;}=[];
    public static Settings Load()=>LoadFrom(Folder);
    internal static Settings LoadFrom(string folder)
    {
        var file=Path.Combine(folder,"settings.json");
        try{return File.Exists(file)?JsonSerializer.Deserialize<Settings>(File.ReadAllText(file))??throw new JsonException():new();}
        catch(Exception ex) when(ex is IOException or UnauthorizedAccessException or JsonException)
        {return new(){ReadError=true};}
    }
    [System.Text.Json.Serialization.JsonIgnore]public bool ReadError{get;set;}
    public void Save()=>SaveTo(Folder);
    internal void SaveTo(string folder)
    {
        var file=Path.Combine(folder,"settings.json");
        if(ReadError)throw new Problem("Не удалось прочитать сохранённые отпечатки. Проверьте "+file);
        if(!Remember)Addresses=[];
        if(!History)Log.Clear();
        var path=file+"."+Guid.NewGuid().ToString("N");
        if(OperatingSystem.IsMacOS()){
            Directory.CreateDirectory(folder,PrivateFile|UnixFileMode.UserExecute);
            var stream=new FileStream(path,new FileStreamOptions{
                Mode=FileMode.CreateNew,Access=FileAccess.Write,Share=FileShare.None,UnixCreateMode=PrivateFile});
            try{
                using(stream)JsonSerializer.Serialize(stream,this);
                File.Move(path,file,true);
            }finally{File.Delete(path);}
        }else{
            Directory.CreateDirectory(folder);
            File.WriteAllText(path,JsonSerializer.Serialize(this));
            File.Move(path,file,true);
        }
    }
}
