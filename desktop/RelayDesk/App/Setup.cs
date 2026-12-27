using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Microsoft.Win32;
using System.Diagnostics;
using System.Runtime.Versioning;
using System.Security.Cryptography;

namespace AutoTurnRelay;

[SupportedOSPlatform("windows")]
internal sealed class Setup : Shell
{
    const string Key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\AutoTurnRelay";
    const string Exe="AutoTurnRelay.exe";
    static string Source=>Environment.ProcessPath!;
    static string? Installed=>Registry.CurrentUser.OpenSubKey(Key)?.GetValue("InstallLocation") as string;
    static string DefaultFolder=>Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs",BrandName);
    string folder=Installed??DefaultFolder;
    string Target=>Path.Combine(folder,Exe);
    bool shortcut=true,done;
    readonly bool remove;
    public Setup(bool uninstall,Settings? settings=null):base(settings)
    {
        remove=uninstall;
        Title=(remove?"Удаление":Installed==null?"Установка":"Обновление")+" · "+BrandName;
        Width=705;Height=521;MinHeight=430;MinWidth=620;CanResize=false;
        Closing+=(_,e)=>e.Cancel=busy;
        Draw();
    }
    static string Hash(string path)
    {
        using var stream=File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(stream));
    }
    static void CheckInstalled(string target)
    {
        using var key=Registry.CurrentUser.OpenSubKey(Key);
        if(!string.Equals(Installed,Path.GetDirectoryName(target),StringComparison.OrdinalIgnoreCase) ||
           key?.GetValue("FileHash") as string!=Hash(target))
            throw new Problem("Уже существующий файл не принадлежит этой установке или был изменён. Проверьте папку.");
    }
    public static bool Relaunch(string[] args)
    {
        if(!args.Contains("--uninstall") || Installed==null || !string.Equals(Source,Path.Combine(Installed,Exe),StringComparison.OrdinalIgnoreCase))return false;
        var tmp=Path.Combine(Path.GetTempPath(),"AutoTurn-Remove-"+Guid.NewGuid().ToString("N")+".exe");
        File.Copy(Source,tmp);
        Process.Start(new ProcessStartInfo(tmp,"--remove-ui"){UseShellExecute=false});
        return true;
    }
    static string Link(Environment.SpecialFolder where)=>Path.Combine(Environment.GetFolderPath(where),BrandName+".lnk");
    void Shortcut(Environment.SpecialFolder where,bool add)
    {
        var path=Link(where);
        if(!add && !File.Exists(path))return;
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell")!)!;
        dynamic link=shell.CreateShortcut(path);
        if(File.Exists(path) && !string.Equals((string)link.TargetPath,Target,StringComparison.OrdinalIgnoreCase))return;
        if(!add){File.Delete(path);return;}
        link.TargetPath=Target;link.WorkingDirectory=folder;link.Description=BrandName;
        link.Save();
    }
    void Install()
    {
#if !PUBLISHED_SETUP
        throw new Problem("Используйте автономную сборку Setup.exe.");
#else
        Directory.CreateDirectory(folder);
        bool replace=File.Exists(Target);
        if(replace)CheckInstalled(Target);
        var temp=Path.Combine(folder,Guid.NewGuid().ToString("N")+".new");
        try{
            File.Copy(Source,temp);
            string hash=Hash(temp);
            if(hash!=Hash(Source))throw new Problem("Не удалось проверить копию приложения.");
            File.Move(temp,Target,replace);
            using var k=Registry.CurrentUser.CreateSubKey(Key);
            k.SetValue("DisplayName",BrandName);
            k.SetValue("DisplayVersion","0.1.2");
            k.SetValue("InstallLocation",folder);
            k.SetValue("DisplayIcon",Target);
            k.SetValue("FileHash",hash);
            k.SetValue("UninstallString","\""+Target+"\" --uninstall");
            k.SetValue("NoModify",1);k.SetValue("NoRepair",1);
        }finally{if(File.Exists(temp))File.Delete(temp);}
#endif
    }
    void Remove()
    {
        CheckInstalled(Target);
        File.Delete(Target);
        Shortcut(Environment.SpecialFolder.Programs,false);
        Shortcut(Environment.SpecialFolder.DesktopDirectory,false);
        Registry.CurrentUser.DeleteSubKey(Key,false);
        if(!Directory.EnumerateFileSystemEntries(folder).Any())Directory.Delete(folder,false);
    }
    async Task Apply()
    {
        busy=true;error="";Draw();
        try{
            if(remove)await Task.Run(Remove);
            else {
                await Task.Run(Install);
                try{Shortcut(Environment.SpecialFolder.Programs,true);Shortcut(Environment.SpecialFolder.DesktopDirectory,shortcut);}
                catch(Exception){error="Установлено, но не удалось создать ярлык. Путь — "+Target;}
            }
            done=true;
        } finally{busy=false;Draw();}
    }
    async Task Pick()
    {
        var list=await StorageProvider.OpenFolderPickerAsync(new(){Title="Где создать папку AutoTurn Relay?",AllowMultiple=false});
        if(list.FirstOrDefault()?.TryGetLocalPath() is {} dir){folder=Path.Combine(dir,BrandName);Draw();}
    }
    Control Art()
    {
        var c=new Canvas{Width=142,Height=106};
        void Block(int x,int y,int w,int h,IBrush brush,int radius=0)
        {
            var b=new Border{Background=brush,Width=w,Height=h,CornerRadius=new(radius)};
            Canvas.SetLeft(b,x);Canvas.SetTop(b,y);c.Children.Add(b);
        }
        for(int x=0;x<12;x++)for(int y=0;y<8;y++)Block(4+12*x,4+13*y,3,3,Line);
        Block(68,62,7,30,Red);Block(17,88,108,6,Red);
        foreach(int x in new[]{11,65,119})Block(x,85,13,13,Red);
        foreach(int y in new[]{10,41}){
            Block(26,y,91,27,Fg,5);Block(34,y+9,9,9,Bg);Block(49,y+9,9,9,Red);
            Block(92,y+9,5,9,Bg);Block(103,y+9,5,9,Bg);
        }
        return c;
    }
    protected override void Draw()
    {
        var head=GridOf("*,Auto",Brand(),V(0,Txt("powered by",12,Muted,true),Txt("LENCHA_",12,Red,true)));
        bool update=Installed!=null;
        var action=remove?"Удалить":update?"Обновить":"Установить";
        var view=V(20,Hero("WINDOWS / X64",done?"Готово":remove?"Удалить с ПК":update?"Обновление":BrandName,Art(),38));
        view.Children.Add(Txt(done?(remove?"Приложение удалено. Серверы продолжат работу.":"Программа установлена. Для подключения подготовьте IP и данные SSH."):
            remove?"Удалятся приложение и его ярлыки. Локальные настройки, журнал и серверы останутся без изменений.":
            update?"Закройте приложение. При обновлении локальные настройки сохранятся.":"Управляйте панелью на одном сервере или настройте каскад из двух VPS.",15,Muted));
        if(busy)view.Children.Add(new ProgressBar{IsIndeterminate=true,Foreground=Red,Height=7});
        else if(!done){
            var displayPath=folder==DefaultFolder?@"%LocalAppData%\Programs\AutoTurn Relay":folder;
            var rows=new List<Control>{Row("Папка установки",displayPath,update?Txt("0.1.2",13,Muted,true):Btn("Изменить",()=>Safe(Pick),small:true))};
            if(!remove)rows.Add(Row("Ярлык на рабочем столе","",Toggle("Ярлык",shortcut,()=>{shortcut=!shortcut;Draw();})));
            view.Children.Add(Rows(rows.ToArray()));
        }
        Layout(head,view,busy?new Border():Btn(done?"Закрыть":"Отмена",Close),busy || (done && remove)?new Border():
            Btn(done?"Запустить":action,()=>{if(done){Process.Start(new ProcessStartInfo(Target){UseShellExecute=true});Close();}else Safe(Apply);},true,"up"));
    }
}
