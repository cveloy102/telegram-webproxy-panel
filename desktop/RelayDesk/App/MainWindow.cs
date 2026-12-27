using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using System.Diagnostics;
using System.Globalization;
using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace AutoTurnRelay;

internal sealed partial class MainWindow : Shell
{
    enum Page { Connect, Trust, Options, Review, Work, Result, Manage, Log, Settings }
    Page page,previous;
    readonly Credentials[] users=[new(),new()];
    readonly IConnectionNode[] nodes;
    readonly string[] states=["",""];
    readonly string[] problems=["",""];
    bool pair=true,adding,checking,servicing,verified;
    bool closePromptOpen;
    string pendingAction="";
    bool PanelConnected=>verified && Host.Role=="panel" && Entry.Connected && (!pair || Exit!.Connected);
    int Count=>pair?2:1;
    IConnectionNode Entry=>nodes[0];
    IConnectionNode? Exit=>pair?nodes[1]:null;
    Host Host=>Entry.State;
    string domain="",email="",exitName="Норвегия",port="51821",result="",current="",lastAction="";
    static readonly string[] Labels=["Hysteria 2","AmneziaWG 3.1","qWDTT","СВАЛКА","BuferTURN"];
    static readonly string[] Keys=["hy2","awg","qwdtt","svalka","buferturn"];
    readonly string[] domains=["","","","",""],ports=["24443","51820","56000","",""];
    readonly bool[] enabled=new bool[5];
    readonly List<string> steps=[];
    Config? plan;
    Release release=new("","","");
    CancellationTokenSource? cancel;
    Deployment? deployment;
    readonly Action savePreferences;
    readonly Func<CancellationToken,Task<Release>> latestRelease;
    string journalStage="Запуск операции";
    public MainWindow():this(null,null){}
    internal MainWindow(Settings? settings,Action? save,Func<Credentials,IConnectionNode>? connect=null,
        Func<CancellationToken,Task<Release>>? latest=null):base(settings)
    {
        if(OperatingSystem.IsMacOS() && (Screens.ScreenFromPoint(Position)??Screens.Primary) is {} screen && screen.Scaling>0)
            SetMacInitialSize(new(screen.WorkingArea.Width/screen.Scaling,screen.WorkingArea.Height/screen.Scaling));
        savePreferences=save??prefs.Save;
        latestRelease=latest??Release.Latest;
        nodes=connect==null?[new Node(users[0]),new Node(users[1])]:[connect(users[0]),connect(users[1])];
        if(prefs.Remember && prefs.Addresses.Length is 1 or 2){
            pair=prefs.Addresses.Length==2;
            for(int i=0;i<Count;i++)if(prefs.Addresses[i] is [var a,var p,var u]){users[i].Ip=a;users[i].Port=p;users[i].Login=u;}
        }
        Closing+=(_,e)=>{
            bool mac=OperatingSystem.IsMacOS();
            if(busy && (e.CloseReason==WindowCloseReason.WindowClosing || (mac && e.CloseReason==WindowCloseReason.ApplicationShutdown))){
                e.Cancel=true;
                // Cmd+Q can be repeated while the first confirmation is still on screen.
                if(mac && closePromptOpen)return;
                closePromptOpen=mac;
                Safe(async()=>{
                    try{
                        if(await Dialog("Закрыть приложение?","Запущенный на сервере этап продолжится. Следующие этапы автоматически не начнутся.","Закрыть",true)){
                            cancel?.Cancel();busy=false;Close();
                        }
                    }finally{closePromptOpen=false;}
                });
            }
        };
        Closed+=(_,_)=>Disconnect();
        Draw();
    }
    // Work area is in pixels, but startup size is specified in logical points.
    // Leave room for native title bar and keep resizing available.
    internal static Size MacInitialSize(Size workArea)
    {
        if(!double.IsFinite(workArea.Width) || !double.IsFinite(workArea.Height) || workArea.Width<=0 || workArea.Height<=0)
            return new(1060,682);
        double Fit(double area,double preferred,double margin)=>Math.Min(preferred,Math.Max(1,Math.Floor(Math.Min(area*.94,area-margin))));
        return new(Fit(workArea.Width,1440,32),Fit(workArea.Height,900,50));
    }
    internal void SetMacInitialSize(Size workArea)
    {
        var size=MacInitialSize(workArea);
        MinWidth=Math.Min(826,size.Width);MinHeight=Math.Min(545,size.Height);
        Width=size.Width;Height=size.Height;
    }
    void Disconnect(){verified=false;foreach(var n in nodes)n.Dispose();}
    void NewConnection(bool maintenance=false)
    {
        servicing=maintenance;pendingAction="";
        foreach(var u in users)u.Password=u.Passphrase="";
        foreach(var n in nodes)n.State=new();
        Array.Clear(enabled);Array.Fill(domains,"");
        domain=email="";exitName="Норвегия";port="51821";
        Go(Page.Connect);
    }
    void Go(Page p)
    {
        if(p is Page.Log or Page.Settings && page is not (Page.Log or Page.Settings))previous=page;
        if(p==Page.Manage){servicing=true;pendingAction="";adding=false;}
        if(p==Page.Connect){Disconnect();Array.Fill(states,"");Array.Fill(problems,"");plan=null;deployment=null;adding=false;}
        page=p;error="";Draw();
    }
    void OpenConnection(bool cascade)
    {
        pair=cascade;Go(Page.Connect);
    }
    void SwitchTheme(){prefs.Light=!prefs.Light;savePreferences();Draw();}
    Control Header()
    {
        var main=page is not (Page.Log or Page.Settings);
        var nav=H(4,Flat("Установка","entry",main && !servicing,()=>{
                if(!verified && servicing){servicing=false;pendingAction="";Go(Page.Connect);}
                else NewConnection();
            }),
            Flat("Обслуживание","refresh",main && servicing,()=>Go(Page.Manage)),
            Flat("Журнал","log",page==Page.Log,()=>Go(Page.Log)),new Border{Width=1,Height=24,Background=Line,Margin=new(12,0)},
            Flat("","theme",false,SwitchTheme,"Сменить тему"),Flat("","settings",page==Page.Settings,()=>Go(Page.Settings),"Настройки"));
        nav.IsEnabled=!busy;
        return GridOf("*,Auto",Brand(),nav);
    }
    protected override void Draw()
    {
        if(busy || page==Page.Work){Work();return;}
        switch(page){
            case Page.Connect: Connection();break;
            case Page.Trust: Trust();break;
            case Page.Options: Options();break;
            case Page.Review: Review();break;
            case Page.Result: Result();break;
            case Page.Manage: Manage();break;
            case Page.Settings: Preferences();break;
            case Page.Log: History();break;
        }
    }
    TextBox Input(string label,string value,string hint,Action<string> change,bool secret=false,int limit=255)
    {
        var b=new TextBox{Text=value,Watermark=hint,PasswordChar=secret?'●':'\0',FontFamily=Mono,FontSize=14,
            Background=Bg,BorderBrush=Line,Foreground=Fg,MaxLength=limit,RevealPassword=false};
        AutomationProperties.SetName(b,label);
        b.TextChanging+=(_,_)=>change(b.Text??"");
        if(secret){b.ContextFlyout=null;b.ContextMenu=null;}
        return b;
    }
    Control Field(string title,Control c)=>V(7,Txt(title,13,Muted),c);
    Control Secret(string title,string text,Action<string> set)
    {
        var field=Input(title,text,"",set,true,2048);
        var eye=Flat("","eye",false,()=>field.RevealPassword=!field.RevealPassword,"Показать или скрыть");
        field.InnerRightContent=eye;
        return Field(title,field);
    }
    async Task Pick(Credentials user)
    {
        var files=await StorageProvider.OpenFilePickerAsync(new(){Title="Приватный SSH-ключ OpenSSH или PEM",AllowMultiple=false});
        if(files.FirstOrDefault()?.TryGetLocalPath() is {} path){user.KeyFile=path;user.Passphrase="";Draw();}
    }
    Control Server(int i)
    {
        var u=users[i];
        var state=states[i];
        var status=Badge(state==""?"НЕ ПРОВЕРЕН":state,state==""?Muted:state=="ДОСТУПЕН"?Green:Alert);
        var title=GridOf("*,Auto",H(12,Glyph(i==1?"exit":"entry",Red,27),Txt(i==1?"Выход":pair?"Вход":"Основной сервер",22)),status);
        var host=GridOf("*,100",Field("IP-адрес",Input("IP-адрес",u.Ip,i==0?"192.0.2.14":"198.51.100.27",x=>u.Ip=x)),
            Field("Порт SSH",Input("Порт SSH",u.Port,"22",x=>u.Port=x,false,5)));host.ColumnSpacing=14;
        void Auth(bool key){if(u.UseKey==key)return;u.UseKey=key;u.Password=u.Passphrase="";Draw();}
        var methods=GridOf("*,*",Flat("Пароль","",!u.UseKey,()=>Auth(false)),Flat("SSH-ключ","",u.UseKey,()=>Auth(true)));
        foreach(var b in methods.Children)b.HorizontalAlignment=HorizontalAlignment.Stretch;
        var mode=Box(methods,3,3,null,12);mode.Background=Bg;
        var login=GridOf("*,1.4*",Field("Логин",Input("Логин",u.Login,"root",x=>u.Login=x)),Field("Способ входа",mode)); login.ColumnSpacing=14;
        var stack=V(17,title,host,login);
        if(u.UseKey){
            var file=Txt(u.KeyFile==""?"Выберите файл":Path.GetFileName(u.KeyFile),14,u.KeyFile==""?Muted:Fg,true);
            file.TextTrimming=TextTrimming.CharacterEllipsis;file.TextWrapping=TextWrapping.NoWrap;
            var button=ButtonOf(GridOf("*,Auto",file,Glyph("folder",Muted)),()=>Safe(()=>Pick(u)),"Выбрать ключ",Bg);
            button.HorizontalAlignment=HorizontalAlignment.Stretch;button.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            stack.Children.Add(Field("Приватный ключ",button));
            if(u.KeyFile!="")stack.Children.Add(Secret("Пароль ключа · если задан",u.Passphrase,x=>u.Passphrase=x));
        }else stack.Children.Add(Secret("Пароль",u.Password,x=>u.Password=x));
        if(problems[i]!="")stack.Children.Add(Txt(problems[i],13,Alert));
        return Box(stack,21,21,problems[i]!=""?Red:Line);
    }
    void Connection()
    {
        var mode=Box(H(2,Flat("Один сервер","single",!pair,()=>OpenConnection(false)),Flat("Каскад","pair",pair,()=>OpenConnection(true))),4,4,null,14);
        var req=Rows(Row("Система","Ubuntu 24.04 LTS · x86_64",Glyph("single",Fg)),Row("Ресурсы","От 1 ГБ ОЗУ и 2 ГБ на диске",Glyph("entry",Fg)),
            Row("Доступ","root или sudo без пароля",Glyph("lock",Fg)),Row("Домен","Одна A-запись на IP сервера",Glyph("exit",Fg)),
            Row("Порты","Входящие TCP 80 и 443",Glyph("settings",Fg)));
        var grid=GridOf("*,*",Server(0),pair?Server(1):req);grid.ColumnSpacing=18;
        var view=V(18,Hero(servicing?"02 / MAINTENANCE":"01 / CONNECTION","Подключение",mode));
        if(servicing)view.Children.Add(Txt(ActionTitle(pendingAction)+" · Укажите данные SSH для установленной панели.",14,Muted));
        view.Children.Add(grid);
        Layout(Header(),view,
            servicing?Btn("Назад",()=>Go(Page.Manage)):
                GridOf("Auto,*",Pad(Glyph("lock",Muted,16),7,0),Txt("Пароли и приватные ключи не сохраняются.",12,Muted,true)),
            Btn(problems.Any(p=>p!="")?"Повторить проверку":servicing?"Подключиться":"Проверить подключение",()=>Start(Probe,true),true,"arrow"));
    }
    void Start(Func<CancellationToken,Task> run,bool check)
    {
        if(busy)return;
        checking=check;steps.Clear();current=check?"Проверка подключения":"Запуск операции";error="";busy=true;
        journalStage=current;cancel=new();Draw();
        Safe(async()=>{
            try {await run(cancel.Token);}
            catch(Exception e){
                string warning="";
                if(!check){
                    page=Page.Work;
                    warning=Remember(lastAction,journalStage+" · "+FailureText(e,journal:true));
                }
                busy=false;Fail(e,warning);return;
            }
            finally{busy=false;cancel.Dispose();cancel=null;}
            if(page==Page.Manage && pendingAction!=""){
                var action=pendingAction;pendingAction="";
                if(error==""){ServiceAction(action);return;}
            }
            Draw();
        });
    }
    void Report(string msg)
    {
        // Remote status can include arbitrary command output. Retain the last
        // recognized deployment stage instead of persisting an unknown message.
        string label=msg,node="";
        foreach(var n in nodes.Take(Count)){
            if(n.Ip!="" && msg.StartsWith(n.Ip+" · ",StringComparison.Ordinal)){
                label=msg[(n.Ip.Length+3)..];node=n==Entry?(pair?"Вход: ":""):"Выход: ";break;
            }
        }
        if(label is "Повторная проверка перед запуском" or "Сохранение копии" or "Проверка выхода" or
            "Проверка HTTPS и служб" or "Подготовка входа" or "Установка выхода" or "Проверка туннеля" or
            "Обновление мониторинга выхода" or "Настройка панели" or "Включение каскада" or
            "Загрузка панели с GitHub" or "Подготовка туннеля" or "Проверка IP и включение каскада")
            journalStage=node+label;
        current=msg;steps.Add(msg);Draw();
    }
    async Task PerHost(Func<int,Task> call)
    {
        Array.Fill(problems,"");Array.Fill(states,"");
        await Task.WhenAll(Enumerable.Range(0,Count).Select(async i=>{
            try{await call(i);states[i]="ДОСТУПЕН";}
            catch(Problem e){problems[i]=e.Message;states[i]=e is Lost?"НЕТ СВЯЗИ":"ОШИБКА";}
        }));
        if(problems.Any(p=>p!="")){page=Page.Connect;Disconnect();throw new Problem("Проверка не пройдена. Изменения не запускались.");}
    }
    async Task Probe(CancellationToken ct)
    {
        if(prefs.ReadError)throw new Problem("Не удалось прочитать файл настроек.");
        await PerHost(i=>{users[i].Validate();return Task.CompletedTask;});
        if(pair && Entry.Ip==Exit!.Ip)throw new Problem("Для каскада нужны разные IP-адреса.");
        await PerHost(async i=>{
            await nodes[i].Connect(null,ct);
            if(prefs.Pins.TryGetValue(users[i].Address,out var pin) && pin!=nodes[i].Key)
                throw new Problem("Ключ изменился. Вход заблокирован.\nБыло "+pin+"\nСейчас "+nodes[i].Key+"\nСверьте отпечаток в консоли VPS.");
        });
        if(Enumerable.Range(0,Count).Any(i=>!prefs.Pins.ContainsKey(users[i].Address)))page=Page.Trust;
        else await Authenticate(ct);
    }
    void Trust()
    {
        var view=V(20,Hero("01 / SSH","Первое подключение"));
        for(int i=0;i<Count;i++)view.Children.Add(Box(V(10,Txt(users[i].Address,18),Txt(nodes[i].Key,15,Fg,true))));
        view.Children.Add(Notice("Сверьте SHA256 с отпечатками в консоли хостера. Подтверждённые ключи будут сохранены на этом ПК."));
        Layout(Header(),view,Btn("Назад",()=>Go(Page.Connect)),Btn("Доверять и проверить",()=>{
            for(int i=0;i<Count;i++)prefs.Pins[users[i].Address]=nodes[i].Key;
            savePreferences();Start(Authenticate,true);
        },true,"arrow"));
    }
    async Task Authenticate(CancellationToken ct)
    {
        page=Page.Connect;
        await PerHost(async i=>{
            var n=nodes[i];await n.Connect(prefs.Pins[users[i].Address],ct);
            n.State=await n.Call<Host>(new{op="inspect"},ct);
        });
        foreach(var n in nodes.Take(Count)){
            if(n.State.Job is {Running:true} job){
                Report("Продолжается задача "+n.Ip);
                await Deployment.Wait(n,job,Report,ct);
                n.State=await n.Call<Host>(new{op="inspect"},ct);
            }
        }
        Deployment.CheckPair(Entry,Exit);
        if(servicing && Host.Role!="panel"){
            Disconnect();
            throw new Problem("На сервере "+Entry.Ip+" панель не найдена. Проверьте адрес или выберите «Установка». Изменений на VPS нет.");
        }
        if(prefs.Remember){prefs.Addresses=users.Take(Count).Select(u=>new[]{u.Ip,u.Port,u.Login}).ToArray();savePreferences();}
        if(Host.ExitIp!=""){exitName=Host.Name;port=Host.Port.ToString();}
        domain=Host.Domain!=""?Host.Domain:domain;
        adding=false;
        verified=true;
        servicing=Host.Role=="panel";
        page=servicing?Page.Manage:Page.Options;
        var failures=nodes.Take(Count).Where(n=>n.State.Job is {Error.Length:>0}).Select(n=>n.Ip+" · "+n.State.Job!.Error);
        if(failures.Any())error="Предыдущая задача — "+string.Join("\n",failures);
    }
    bool Installed(int i)=>Host.Components?.Contains(Keys[i])==true;
    static string Suggest(string sub,string name)
    {
        var parts=name.Split('.');
        return sub+"."+string.Join('.',parts.Skip(parts.Length>2?1:0));
    }
    void Options()
    {
        var view=V(17,Hero("02 / COMPONENTS",adding?"Добавить компоненты":"Настройка панели",
            Badge(pair?"ОБА УЗЛА ДОСТУПНЫ":"СЕРВЕР ДОСТУПЕН",Green),40));
        var details=V(10,Txt(Entry.Ip+" · "+Host.Summary+(pair?"    /    "+Exit!.Ip+" · "+Exit.State.Summary:""),12,Muted,true));
        view.Children.Add(details);
        if(!adding){
            var top=GridOf("*,*",Field("Домен панели и Telegram WEB",Input("Домен",domain,"panel.example.com",v=>domain=v)),
                Field("Email для HTTPS · необязательно",Input("Email",email,"mail@example.com",v=>email=v)));top.ColumnSpacing=14;view.Children.Add(top);
            if(pair){
                var end=GridOf("*,*",Field("Название выхода",Input("Название выхода",exitName,"Норвегия",v=>exitName=v,false,60)),
                    Field("UDP-порт выхода",Input("Порт выхода",port,"51821",v=>port=v,false,5)));
                end.ColumnSpacing=14;end.IsEnabled=Host.ExitIp=="";view.Children.Add(end);
            }
        }
        var rows=new List<Control>();
        for(int index=0;index<Keys.Length;index++){
            int i=index;
            var controls=H(12);
            if(Installed(i))controls.Children.Add(Badge("УСТАНОВЛЕН",Green));
            else{
                if(enabled[i]){
                    var d=Input("Домен "+Labels[i],domains[i],"Домен",x=>domains[i]=x);d.Width=207;controls.Children.Add(d);
                    if(i<3){var p=Input("Порт "+Labels[i],ports[i],"Порт",x=>ports[i]=x,false,5);p.Width=82;controls.Children.Add(p);}
                }
                controls.Children.Add(Toggle(Labels[i],enabled[i],()=>{
                    enabled[i]=!enabled[i];
                    if(enabled[i] && domains[i]=="" && domain.Contains('.'))domains[i]=Suggest(i==3?"sync":Keys[i],domain);
                    Draw();
                }));
            }
            rows.Add(Row(Labels[i]+"   ·   "+(i<2?"UDP":i==2?"TCP и UDP":"HTTPS"),"",controls));
        }
        view.Children.Add(Rows(rows.ToArray()));
        view.Children.Add(Txt("При проверке VPS загрузит установщик из main репозитория cveloy102/telegram-webproxy-panel и выполнит его проверки без установки.",12,Muted));
        Layout(Header(),view,Btn("Назад",()=>Go(adding?Page.Manage:Page.Connect)),Btn("Проверить DNS и порты",()=>Prepare(adding?"add":"install"),true,"arrow"));
    }
    static int Port(string value)=>int.TryParse(value,out int n)&&n>=1024&&n<=65535?n:throw new Problem("Порт должен быть от 1024 до 65535.");
    internal static string Domain(string value)
    {
        try{
            var name=new IdnMapping().GetAscii(value.Trim().TrimEnd('.')).ToLowerInvariant();
            if(name.Contains('.') && name.Length<=253 && Uri.CheckHostName(name)==UriHostNameType.Dns &&
                name.Split('.').All(p=>Regex.IsMatch(p,"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")))return name;
        }catch(ArgumentException){}
        throw new Problem("Нужен домен вида panel.example.com, без https://, порта или пути.");
    }
    void Prepare(string mode)
    {
        if(mode=="resume" && Host.Phase!="preparing")throw new Problem("Продолжить можно только незавершённую установку. Проверьте состояние сервера.");
        var parts=new Dictionary<string,Part>();
        if(mode is "install" or "add"){
            domain=Domain(domain);
            for(int i=0;i<Keys.Length;i++)if(!Installed(i)&&enabled[i])
                parts.Add(Keys[i],new(Domain(domains[i]),i<3?Port(ports[i]):0));
            if(mode=="add" && (parts.Count==0 || (parts.Count>1 && parts.ContainsKey("buferturn"))))
                throw new Problem("Выберите новые компоненты. На работающей панели BuferTURN добавляется отдельно.");
        }
        if(pair && (string.IsNullOrWhiteSpace(exitName)||exitName.Any(char.IsControl)))throw new Problem("Укажите название выхода.");
        plan=new(mode,domain,email.Trim(),Entry.Ip,Exit?.Ip??"",exitName.Trim(),pair?Port(port):0,parts);
        lastAction=ActionTitle(mode);
        Start(async ct=>{
            if(mode is "install" or "add" or "update" or "resume"){
                Report("Проверка версии на GitHub");
                release=await latestRelease(ct);
                if(mode=="update" && Host.Revision==release.Revision && Host.Phase=="complete" && !pair)
                    throw new Problem("Установлена последняя версия панели.");
            }else release=new("","","");
            deployment=new(Entry,Exit,plan,release,Report);
            if(release.Version!=""){
                Report("Проверка требований VPS, доменов и портов");
                await deployment.Validate(ct);
            }
            page=Page.Review;
        },true);
    }
    void Review()
    {
        var cfg=plan!;
        var rows=new List<Control>{Row(pair?"Вход":"Сервер",cfg.Ip,Txt(cfg.Domain,14,Fg,true))};
        if(pair)rows.Add(Row("Выход",cfg.ExitIp,Txt(cfg.Name+" · UDP "+cfg.Port,14,Fg,true)));
        if(release.Version!="")rows.Add(Row("Relay Panel · main","GitHub · "+release.Revision[..10],
            Txt((Host.Version!=""?Host.Version+"  →  ":"")+release.Version,14,Fg,true)));
        foreach(var (key,part) in cfg.Parts){
            rows.Add(Row(Labels[Array.IndexOf(Keys,key)],part.Domain,Txt(part.Port==0?"HTTPS":(key=="qwdtt"?"TCP + UDP ":"UDP ")+part.Port,14,Fg,true)));
        }
        string message=cfg.Mode switch{
            "install"=>"На входе откройте TCP 80 и 443 и порты выбранных компонентов."+(pair?" На выходе откройте UDP "+cfg.Port+". После проверки IP каскад включится для клиентов.":"")+" На VPS будут установлены пакеты и настроены сетевые службы.",
            "resume"=>(pair?"Продолжится только установка панели на входе. Сопряжение и мониторинг выхода не изменятся. Каскад не будет переключён. ":"Продолжится установка панели на сервере. ")+
                "Используются сохранённые параметры. Возможен краткий перерыв связи. Если выбирали BuferTURN, после завершения проверьте список компонентов. Если его нет, добавьте отдельно с исходным доменом.",
            "backup"=>"Копия в /var/backups/relay-panel/ содержит все ключи без шифрования. Для переноса используйте зашифрованную копию из панели.",
            "health"=>"Проверим службы и HTTPS. При успешной проверке завершим ожидающую HTTPS установку.",
            "enable"=>"После проверки выходного IP клиентские службы перезапустятся. Соединения ненадолго прервутся.",
            "add" when cfg.Parts.ContainsKey("buferturn")=>"Будет установлен отдельный сервис BuferTURN. Панель не обновляется.",
            _=>(pair && cfg.Mode=="update"?"Сначала обновится мониторинг выхода. ":"")+"Перед заменой панели штатный установщик создаст копию для отката. Возможен краткий перерыв связи. Ключи и пользователи сохранятся."};
        Layout(Header(),V(20,Hero("03 / REVIEW",lastAction,null,39),Rows(rows.ToArray()),Notice(message)),
            Btn("Назад",()=>Go(cfg.Mode is "install" or "add"?Page.Options:Page.Manage)),
            Btn(cfg.Mode switch{"install"=>"Установить панель","update"=>"Обновить","resume"=>"Продолжить установку","health"=>"Проверить","enable"=>"Включить каскад","backup"=>"Создать копию",_=>"Добавить"},
                ()=>Start(Execute,false),true,"up"));
    }
    async Task Execute(CancellationToken ct)
    {
        result=await deployment!.Execute(ct);
        error=Remember(lastAction,"Готово").TrimStart();page=Page.Result;
    }
    string Remember(string title,string detail)
    {
        if(!prefs.History)return "";
        prefs.Log.Insert(0,new(DateTime.Now,title,Entry.Ip+" · "+detail));
        prefs.Log=prefs.Log.Take(150).ToList();
        try{savePreferences();return "";}
        catch(Exception){return "\nНе удалось сохранить журнал на этом компьютере.";}
    }
    void Work()
    {
        var view=V(20,Hero(checking?"CHECK":"04 / DEPLOY",!busy?"Проверьте сервер":checking?"Проверка":lastAction,null,39),
            Box(V(18,Txt(current,19),new ProgressBar{Height=7,IsIndeterminate=busy,Foreground=Red,Background=Line})));
        foreach(var line in steps.TakeLast(5))view.Children.Add(Txt(line,14,Muted,true));
        if(!checking && busy)view.Children.Add(Notice("Не закрывайте приложение до конца. При потере связи текущий этап продолжится на VPS."));
        Layout(Header(),view,Txt(busy?"Ожидание ответа VPS":"Результат не подтверждён",13,Muted,true),
            busy?Btn(checking?"Отмена":"Прекратить ожидание",()=>Safe(async()=>{
                if(checking || await Dialog("Прекратить ожидание?","Уже запущенная задача продолжится на VPS. Следующие этапы не начнутся.","Прекратить",true))cancel?.Cancel();
            })):Btn("Подключиться заново",()=>Go(Page.Connect),true,"refresh"));
    }
    string PanelUrl=>"https://"+Domain(Host.Domain)+"/control/";
    void Result()
    {
        var body=V(18,Hero("05 / READY","Готово",Badge("ЗАВЕРШЕНО",Green)));
        if(plan!.Mode=="backup")body.Children.Add(Notice("Копия на VPS\n"+result));
        else{
            var rows=new List<Control>{Row(lastAction,result,Txt(Host.Version,14,Fg,true)),
                Row("Адрес панели",PanelUrl,Btn("Скопировать",()=>Safe(async()=>await Clipboard!.SetTextAsync(PanelUrl)),small:true))};
            if(pair)rows.Add(Row("Каскад",Exit!.Ip,Badge(Host.Enabled?"ВКЛЮЧЁН":"ВЫКЛЮЧЕН",Host.Enabled?Green:Muted)));
            if(plan.Mode=="install")rows.Add(Row("Первый вход","Код действует 24 часа",Btn("Показать код",ShowCode,false,"eye",true)));
            body.Children.Add(Rows(rows.ToArray()));
        }
        Layout(Header(),body,Btn("Обслуживание",()=>Go(Page.Manage)),Btn("Открыть панель",OpenPanel,true,"up"));
    }
    void ShowCode()=>Safe(async()=>{
        var code=await Entry.Call<JsonElement>(new{op="code"},CancellationToken.None);
        await Dialog("Одноразовый код владельца",code.GetProperty("code").GetString()!,secret:true);
    });
    void OpenPanel()=>Process.Start(new ProcessStartInfo(PanelUrl){UseShellExecute=true});
    static string ActionTitle(string mode)=>mode switch{
        "install"=>"Установка панели","add"=>"Добавление компонентов","backup"=>"Копия для отката",
        "health"=>"Проверка служб","enable"=>"Включение каскада","update"=>"Обновление панели","resume"=>"Продолжение установки",_=>"Обслуживание"};
    void ServiceAction(string action)
    {
        if(!PanelConnected){
            if(verified)NewConnection(true);
            pendingAction=action;
            Go(Page.Connect);
            return;
        }
        if(action=="add"){
            if(Host.Phase!="complete" || Keys.All(x=>Host.Components?.Contains(x)==true)){
                error=Host.Phase!="complete"?"Сначала завершите установку панели.":"Все компоненты уже установлены.";
                Draw();return;
            }
            adding=true;domain=Host.Domain;Array.Clear(enabled);Go(Page.Options);return;
        }
        if(action==""){Go(Page.Manage);return;}
        Prepare(action);
    }
    void Manage()
    {
        adding=false;
        var rows=new List<Control>();
        void Option(string name,string hint,string button,Action act)=>rows.Add(Row(name,hint,Btn(button,act,small:true)));
        if(!PanelConnected){
            Option("Обновить панель","Сравнить установленную версию с последней на GitHub","Проверить версию",()=>ServiceAction("update"));
            Option("Копия для отката","Сохранить данные и ключи на сервере с панелью","Создать копию",()=>ServiceAction("backup"));
            Option("Добавить компоненты","Выбрать недостающие протоколы и сервисы","Выбрать",()=>ServiceAction("add"));
            Option("Диагностика","Проверить службы, HTTPS и выход каскада","Проверить службы",()=>ServiceAction("health"));
            Layout(Header(),V(18,Hero("01 / MAINTENANCE","Обслуживание",Badge("НЕТ ПОДКЛЮЧЕНИЯ")),
                Txt("Выберите действие или подключитесь к серверу с установленной панелью.",15,Muted),Rows(rows.ToArray())),
                Txt("Изменения потребуют подтверждения.",13,Muted,true),
                Btn("Подключить сервер",()=>ServiceAction(""),true,"arrow"));
            return;
        }
        Option(Host.Domain,Entry.Ip+" · Relay Panel "+Host.Version+(Host.Revision.Length>=8?" · "+Host.Revision[..8]:""),"Открыть панель",OpenPanel);
        if(pair)Option("Каскад · "+(Host.Enabled?"включён":"выключен"),Exit!.Ip+" · "+Host.Name,
            Host.Enabled?"Проверить":"Включить",()=>Prepare(Host.Enabled?"health":"enable"));
        if(Host.Phase!="complete")rows.Add(Notice(Host.Phase=="https-pending"?"Службы запущены. Проверьте HTTPS кнопкой «Проверить службы».":"Установка не завершена. Продолжите с сохранёнными параметрами.",true));
        if(Host.Phase=="preparing")
            Option("Продолжить установку",pair?"Только панель на входе · выход и каскад без изменений":"Продолжить с сохранёнными параметрами","Проверить версию",()=>Prepare("resume"));
        else
            Option("Обновить панель",pair?"Панель и мониторинг выхода":"Сравнить с текущим main на GitHub","Проверить версию",()=>Prepare("update"));
        Option("Копия для отката","На сервере с панелью, без шифрования","Создать копию",()=>Prepare("backup"));
        if(Host.Phase=="complete" && Keys.Any(x=>Host.Components?.Contains(x)!=true))
            Option("Добавить компоненты",string.Join(", ",Labels.Where((_,i)=>!Installed(i))),"Выбрать",()=>ServiceAction("add"));
        Option("Первый вход","Только до создания владельца","Показать код",ShowCode);
        Layout(Header(),V(20,Hero("01 / MAINTENANCE","Обслуживание",Badge("НА СВЯЗИ",Green)),Rows(rows.ToArray())),
            Btn("Другой сервер",()=>NewConnection(true)),Btn("Проверить службы",()=>Prepare("health"),true,"refresh"));
    }
    void History()
    {
        var view=V(18,Hero("03 / HISTORY","Журнал"));
        view.Children.Add(prefs.Log.Count==0?Notice("История операций пуста."):Rows(prefs.Log.Select(l=>
            Row(l.Title,l.Detail,Txt(l.When.ToString("dd.MM.yyyy HH:mm"),13,Muted,true))).ToArray()));
        Layout(Header(),view,Btn("Назад",()=>Go(previous)),Btn("Очистить журнал",()=>Safe(async()=>{
            if(await Dialog("Очистить журнал?","Удалить историю операций на этом компьютере?","Очистить",true)){prefs.Log.Clear();savePreferences();Draw();}
        })));
    }
    void Preferences()
    {
        var rows=new List<Control>{
            Row("Светлая тема",OperatingSystem.IsMacOS()?"Для приложения":"Для приложения и установщика",Toggle("Тема",prefs.Light,SwitchTheme)),
            Row("Запоминать адреса","IP, порт и имя пользователя после проверки",Toggle("Запоминать адреса",prefs.Remember,()=>{prefs.Remember=!prefs.Remember;savePreferences();Draw();})),
            Row("Сохранять журнал","Отключение очищает локальную историю",Toggle("Журнал",prefs.History,()=>Safe(async()=>{
                if(!prefs.History || await Dialog("Отключить журнал?","Сохранённая история будет удалена с ПК.","Отключить",true)){
                    prefs.History=!prefs.History;savePreferences();Draw();}
            }))),
            Row("AutoTurn Relay · 0.1.2",OperatingSystem.IsMacOS()?"Для обновления замените приложение версией из нового DMG.":"Для обновления приложения запустите новую версию Setup.",Btn("Шрифты и лицензия",()=>Safe(()=>Dialog("Inter · JetBrains Mono",Node.ReadResource("OFL.txt"))),small:true))};
        foreach(var (address,pin) in prefs.Pins)rows.Add(Row(address,pin,Btn("Забыть",()=>Safe(async()=>{
            if(await Dialog("Забыть ключ "+address+"?","Сначала проверьте смену ключа через консоль хостера. Текущие соединения будут закрыты.","Забыть",true)){
                prefs.Pins.Remove(address);savePreferences();NewConnection();}
        }),small:true)));
        Layout(Header(),V(18,Hero("04 / SETTINGS","Настройки"),Rows(rows.ToArray())),Btn("Назад",()=>Go(previous)),new Border());
    }
}

