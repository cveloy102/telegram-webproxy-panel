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
    public static string Folder=>Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"AutoTurnRelay");
    static string FileName=>Path.Combine(Folder,"settings.json");
    public bool Light{get;set;}
    public bool Remember{get;set;}
    public bool History{get;set;}=true;
    public string[][] Addresses{get;set;}=[];
    public Dictionary<string,string> Pins{get;set;}=[];
    public List<LogItem> Log{get;set;}=[];
    public static Settings Load()
    {
        try{return File.Exists(FileName)?JsonSerializer.Deserialize<Settings>(File.ReadAllText(FileName))??throw new JsonException():new();}
        catch(Exception ex) when(ex is IOException or UnauthorizedAccessException or JsonException)
        {return new(){ReadError=true};}
    }
    [System.Text.Json.Serialization.JsonIgnore]public bool ReadError{get;set;}
    public void Save()
    {
        if(ReadError)throw new Problem("Не удалось прочитать сохранённые отпечатки. Проверьте "+FileName);
        if(!Remember)Addresses=[];
        if(!History)Log.Clear();
        Directory.CreateDirectory(Folder);
        var path=FileName+"."+Guid.NewGuid().ToString("N");
        File.WriteAllText(path,JsonSerializer.Serialize(this));
        File.Move(path,FileName,true);
    }
}
