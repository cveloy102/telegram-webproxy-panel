using AutoTurnRelay;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Automation;
using Avalonia.Headless;
using Avalonia.VisualTree;
using System.Text.Json;
using Xunit;
using System.Reflection;

public class Tests
{
    static readonly Release release=new(new string('a',40),"0.7.0","2026-12-01T00:00:00Z");
    static Config Plan(string mode="install")=>new(mode,"tg.example.com","","192.0.2.1","192.0.2.2","Выход",51821,[]);
    class Fake(string ip,List<string> tasks):IConnectionNode
    {
        public string Ip=>ip;
        public bool Connected{get;private set;}
        public string Key=>"SHA256:fixture";
        public Task Connect(string? pin,CancellationToken ct)
        {
            Connected=pin==Key;
            return Task.CompletedTask;
        }
        public List<JsonElement> Requests{get;}=[];
        public Host State {get;set;}=new(ip);
        public string Fail="";
        public Exception Failure=new Problem("failed");
        public Task<T> Call<T>(object value,CancellationToken ct)
        {
            var json=JsonSerializer.SerializeToElement(value,JsonSerializerOptions.Web);
            Requests.Add(json);
            if(json.GetProperty("op").GetString()=="inspect")return Task.FromResult((T)(object)State);
            var task=json.GetProperty("task").GetString()!;
            tasks.Add(task);
            if(task==Fail)throw Failure;
            State=task switch{
                "prepare"=>State with{ExitIp="192.0.2.2",PublicKey="A",Port=51821},
                "exit"=>State with{Role="exit",Peer="A",PublicKey="B",Port=51821},
                "pair"=>State with{Peer="B"},
                "enable"=>State with{Enabled=true},
                "panel"=>State with{Role="panel",Phase="complete"},_=>State};
            return Task.FromResult((T)(object)new Job("id",task,false,"ok",""));
        }
        public void Dispose(){Connected=false;}
    }
    [Fact]public async Task Cascade()
    {
        List<string> tasks=[];
        var a=new Fake("192.0.2.1",tasks);var b=new Fake("192.0.2.2",tasks);
        var d=new Deployment(a,b,Plan(),release,_=>{});
        await d.Validate(default);await d.Execute(default);
        Assert.Equal(["validate","validate","ready","ready","prepare","exit","pair","panel","enable"],tasks);
        Assert.True(a.State.Enabled);
        tasks.Clear();
        await new Deployment(a,b,Plan("update"),release,_=>{}).Execute(default);
        Assert.Equal(["ready","ready","monitor","panel","enable"],tasks);
        b.State=b.State with{Peer="stranger"};
        Assert.Throws<Problem>(()=>Deployment.CheckPair(a,b));
        Assert.Throws<Problem>(()=>Deployment.CheckPair(a,null));
    }
    [Fact]public async Task FailureAndResume()
    {
        List<string> tasks=[];
        var a=new Fake("192.0.2.1",tasks);var b=new Fake("192.0.2.2",tasks){Fail="validate"};
        var d=new Deployment(a,b,Plan(),release,_=>{});
        await Assert.ThrowsAsync<Problem>(()=>d.Validate(default));Assert.DoesNotContain("prepare",tasks);
        b.Fail="ready";
        await Assert.ThrowsAsync<Problem>(()=>d.Execute(default));Assert.DoesNotContain("prepare",tasks);
        b.Fail="";a.Fail="pair";
        await Assert.ThrowsAsync<Problem>(()=>d.Execute(default));Assert.DoesNotContain("panel",tasks);
        tasks.Clear();a.Fail="";await d.Execute(default);
        Assert.Equal(["ready","ready","pair","panel","enable"],tasks);
    }
    [Fact]public async Task Single()
    {
        List<string> tasks=[];var a=new Fake("192.0.2.1",tasks);
        await new Deployment(a,null,Plan() with{ExitIp=""},release,_=>{}).Execute(default);
        Assert.Equal(["ready","panel"],tasks);
        Assert.Throws<Problem>(()=>Deployment.CheckPair(a,new Fake(a.Ip,tasks)));
    }
    [Theory]
    [InlineData("127.0.0.1")]
    [InlineData("https://a.com")]
    [InlineData("a.com/path")]
    [InlineData("bad:80")]
    [InlineData("x.';echo")]
    public void InvalidDomains(string value)=>Assert.Throws<Problem>(()=>MainWindow.Domain(value));
    [Fact]public void IsolatedSettingsRoundTrip()
    {
        var temp=Directory.CreateTempSubdirectory("AutoTurnRelay-test-");
        try{
            var folder=Path.Combine(temp.FullName,"profile");
            var file=Path.Combine(folder,"settings.json");
            var first=Settings.LoadFrom(folder);
            Assert.False(first.ReadError);
            first.Light=true;first.Pins["192.0.2.1:22"]="SHA256:fixture";first.SaveTo(folder);
            var restored=Settings.LoadFrom(folder);
            Assert.True(restored.Light);Assert.Equal("SHA256:fixture",restored.Pins["192.0.2.1:22"]);
            restored.Light=false;restored.SaveTo(folder);
            Assert.False(Settings.LoadFrom(folder).Light);
            Assert.Single(Directory.GetFiles(folder));
            if(OperatingSystem.IsMacOS()){
                const UnixFileMode privateFile=UnixFileMode.UserRead|UnixFileMode.UserWrite;
                Assert.Equal(privateFile,File.GetUnixFileMode(file));
                Assert.Equal(privateFile|UnixFileMode.UserExecute,File.GetUnixFileMode(folder));
            }
            File.WriteAllText(file,"broken");
            var invalid=Settings.LoadFrom(folder);Assert.True(invalid.ReadError);
            Assert.Throws<Problem>(()=>invalid.SaveTo(folder));
            Assert.Equal("broken",File.ReadAllText(file));
        }finally{temp.Delete(true);}
    }
    [Fact]public void SecretsNotStored()
    {
        var json=JsonSerializer.Serialize(new Settings());
        Assert.DoesNotContain("password",json,StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("passphrase",json,StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("keyfile",json,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("def dispatch(",Node.ReadResource("bridge.py"));
    }
    [Theory]
    [InlineData("pair",false,true)]
    [InlineData("pair",true,true)]
    [InlineData("cancel",false,true)]
    [InlineData("unknown",false,true)]
    [InlineData("remote",false,true)]
    [InlineData("go",false,true)]
    [InlineData("goCache",false,true)]
    [InlineData("lost",false,true)]
    [InlineData("pair",false,false)]
    [InlineData("success",true,true)]
    public async Task ReviewActionHistory(string fault,bool diskFailure,bool history)
    {
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch(()=>{
            const string privateText="PRIVATE-FIXTURE-CREDENTIAL";
            const BindingFlags flags=BindingFlags.Instance|BindingFlags.NonPublic;
            string expected=fault switch{
                "pair"=>"Сначала проверьте сопряжение.", "cancel"=>"Ожидание остановлено",
                "unknown"=>"InvalidOperationException", "remote"=>"Ошибка проверки или выполнения на VPS",
                "go"=>"Сбой команды Go.", "goCache"=>"не настроен кэш модулей", "lost"=>"Связь с VPS потеряна",
                _=>"Готово"};
            int saves=0;
            var prefs=new Settings{History=history};
            var window=new MainWindow(prefs,()=>{saves++;if(diskFailure)throw new IOException(privateText);});
            var type=window.GetType();
            var cfg=Plan("backup") with{ExitIp=""};
            var user=((Credentials[])type.GetField("users",flags)!.GetValue(window)!)[0];
            user.Ip=cfg.Ip;
            var fake=new Fake(cfg.Ip,[]){Fail=fault=="success"?"":"backup",Failure=fault switch{
                "pair"=>new Problem("Сначала проверьте сопряжение."),
                "cancel"=>new OperationCanceledException(privateText),"remote"=>new Problem(privateText),
                "go"=>new Problem("Не выполнено: go (код 1). Подробности: "+privateText),
                "goCache"=>new Problem("go: neither GOMODCACHE nor GOPATH is set: "+privateText),
                "lost"=>new Lost(privateText),
                _=>new InvalidOperationException(privateText)}};
            void Report(string message)=>type.GetMethod("Report",flags)!.Invoke(window,[message]);
            var deployment=new Deployment(fake,null,cfg,release,message=>{
                Report(message);
                if(message.EndsWith("Сохранение копии",StringComparison.Ordinal))Report(cfg.Ip+" · "+privateText);
            });
            type.GetField("pair",flags)!.SetValue(window,false);
            type.GetField("plan",flags)!.SetValue(window,cfg);
            type.GetField("lastAction",flags)!.SetValue(window,"Копия для отката");
            type.GetField("deployment",flags)!.SetValue(window,deployment);
            type.GetMethod("Go",flags)!.Invoke(window,[Enum.Parse(type.GetField("page",flags)!.FieldType,"Review")]);
            window.Show();
            void Click(string name){
                window.UpdateLayout();
                window.GetVisualDescendants().OfType<Button>().Single(b=>AutomationProperties.GetName(b)==name)
                    .RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                window.UpdateLayout();
            }
            string Screen()=>string.Join("\n",window.GetVisualDescendants().OfType<TextBlock>().Select(t=>t.Text));
            try{
                Click("Создать копию");
                string screen=Screen();
                Assert.Contains(fault switch{"remote"=>privateText,"go"=>"Не выполнено: go","goCache"=>"neither GOMODCACHE",
                    "lost"=>"Связь прервалась",_=>expected},screen);
                if(diskFailure)Assert.Contains("Не удалось сохранить журнал",screen);
                Click("Журнал");
                string journal=Screen();
                Assert.DoesNotContain(privateText,journal);
                Assert.DoesNotContain(privateText,JsonSerializer.Serialize(prefs.Log));
                Assert.Equal(history?1:0,saves);
                if(history){
                    Assert.Single(prefs.Log);
                    Assert.Contains(expected,journal);
                    if(fault!="success")Assert.Contains("Сохранение копии",journal);
                }else{Assert.Empty(prefs.Log);Assert.Contains("История операций пуста",journal);}
            }finally{window.Close();}
        },default);
    }
    [Theory]
    [InlineData(true,"preparing",false)]
    [InlineData(false,"preparing",false)]
    [InlineData(true,"complete",false)]
    [InlineData(true,"preparing",true)]
    public async Task RecoveryThroughMaintenance(bool cascade,string phase,bool directUpdate)
    {
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch(()=>{
            List<string> tasks=[];
            var entry=new Fake("192.0.2.1",tasks);
            var exit=new Fake("192.0.2.2",tasks);
            entry.State=entry.State with{Role="panel",Phase=phase,Domain="tg.example.com",Version="0.6.0",
                ExitIp=cascade?exit.Ip:"",Port=cascade?51821:0,PublicKey=cascade?"A":"",Peer=cascade?"B":"",
                Name=cascade?"Выход":"",Enabled=cascade};
            exit.State=exit.State with{Role="exit",Port=51821,PublicKey="B",Peer="A"};
            var savedExit=exit.State;
            var prefs=new Settings{Remember=true,Addresses=cascade?[[entry.Ip,"22","root"],[exit.Ip,"22","root"]]:[[entry.Ip,"22","root"]],
                Pins=new(){[entry.Ip+":22"]=entry.Key,[exit.Ip+":22"]=exit.Key}};
            int index=0, releaseCalls=0;
            var window=new MainWindow(prefs,()=>{},_=>index++==0?entry:exit,_=>{releaseCalls++;return Task.FromResult(release);});
            window.Show();
            void Click(string name){
                window.UpdateLayout();
                window.GetVisualDescendants().OfType<Button>().Single(b=>AutomationProperties.GetName(b)==name)
                    .RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                window.UpdateLayout();
            }
            string Screen()=>string.Join("\n",window.GetVisualDescendants().OfType<TextBlock>().Select(t=>t.Text));
            bool resume=phase=="preparing" && !directUpdate;
            try{
                Click("Обслуживание");
                Click(directUpdate?"Проверить версию":"Подключить сервер");
                foreach(var field in window.GetVisualDescendants().OfType<TextBox>().Where(b=>AutomationProperties.GetName(b)=="Пароль").ToArray())
                    field.Text="fixture";
                Click("Подключиться");
                if(!directUpdate){
                    Assert.Contains(phase=="preparing"?"Продолжить установку":"Обновить панель",Screen());
                    if(resume && cascade)Assert.Contains("выход и каскад без изменений",Screen());
                    Click("Проверить версию");
                }
                Assert.Equal(1,releaseCalls);
                Assert.Equal(cascade?new[]{"validate","validate"}:new[]{"validate"},tasks);
                Assert.All(entry.Requests.Where(r=>r.GetProperty("op").GetString()=="validate"),
                    r=>Assert.Equal("update",r.GetProperty("config").GetProperty("mode").GetString()));
                if(resume){
                    Assert.Contains("сохранённые параметры",Screen());
                    Assert.Contains("BuferTURN",Screen());
                    Assert.Contains("с исходным доменом",Screen());
                    if(cascade){
                        Assert.Contains("Сопряжение и мониторинг выхода не изменятся",Screen());
                        Assert.Contains("Каскад не будет переключён",Screen());
                        Assert.True(exit.Requests.Single(r=>r.GetProperty("op").GetString()=="validate").GetProperty("resumeEntryOnly").GetBoolean());
                    }
                    Click("Продолжить установку");
                    Assert.Equal(cascade?new[]{"validate","validate","ready","ready","panel"}:new[]{"validate","ready","panel"},tasks);
                    Assert.Equal(savedExit,exit.State);
                    Assert.DoesNotContain(exit.Requests,r=>r.GetProperty("op").GetString()=="start");
                    Assert.Equal("panel",entry.Requests.Single(r=>r.GetProperty("op").GetString()=="start").GetProperty("task").GetString());
                    Assert.Contains("ЗАВЕРШЕНО",Screen());
                    Assert.Equal("Продолжение установки",Assert.Single(prefs.Log).Title);
                }else{
                    Assert.Contains("Сначала обновится мониторинг выхода",Screen());
                    Assert.DoesNotContain("Каскад не будет переключён",Screen());
                    Click("Обновить");
                    Assert.Equal(["validate","validate","ready","ready","monitor","panel","enable"],tasks);
                }
            }finally{window.Close();}
        },default);
    }
    [Fact]public async Task GitHub()
    {
        if(Environment.GetEnvironmentVariable("RELAY_TEST_GITHUB")!="1")return;
        var latest=await Release.Latest(default);Assert.Equal(40,latest.Revision.Length);
    }
    static string FixturePython=>Environment.GetEnvironmentVariable("RELAY_TEST_PYTHON")
        ??(OperatingSystem.IsMacOS()?"python3":"python");
    [Theory]
    [InlineData("rsa")]
    [InlineData("ed25519")]
    public async Task Loopback(string kind)
    {
        if(Environment.GetEnvironmentVariable("RELAY_SSH_TEST")!="1")return;
        using var process=System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(FixturePython){
            ArgumentList={System.IO.Path.GetFullPath("../../../ssh_fixture.py",AppContext.BaseDirectory),kind},
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true})!;
        using var timeout=new CancellationTokenSource(30000);
        var ct=timeout.Token;
        var c=new Credentials{Ip="127.0.0.1",Port=(await process.StandardOutput.ReadLineAsync(ct))!,Password="fixture",
            KeyFile=(await process.StandardOutput.ReadLineAsync(ct))!,Passphrase="local-test"};
        using var n=new Node(c);
        c.Validate();await n.Connect(null,ct);
        var pin=n.Key;Assert.StartsWith("SHA256:",pin);
        await n.Connect(pin,ct);
        var host=await n.Call<Host>(new{op="inspect"},ct);
        Assert.Equal("panel",host.Role);
        await Assert.ThrowsAsync<Problem>(()=>n.Connect("changed",ct));
        c.UseKey=true;c.Validate();await n.Connect(pin,ct);
        Assert.Equal("test.example",(await n.Call<Host>(new{op="inspect"},ct)).Domain);
        await process.WaitForExitAsync(ct);Assert.Equal(0,process.ExitCode);
    }
    public static AppBuilder BuildAvaloniaApp()=>AppBuilder.Configure<App>().UseSkia().UseHeadless(new AvaloniaHeadlessPlatformOptions{UseHeadlessDrawing=false});
    [Theory]
    [InlineData("panel")]
    [InlineData("empty")]
    public async Task MaintenanceViaSsh(string role)
    {
        if(Environment.GetEnvironmentVariable("RELAY_SSH_TEST")!="1")return;
        using var fixture=System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(FixturePython){
            ArgumentList={System.IO.Path.GetFullPath("../../../ssh_fixture.py",AppContext.BaseDirectory),role},
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true})!;
        using var timeout=new CancellationTokenSource(20000);
        var ct=timeout.Token;
        var port=await fixture.StandardOutput.ReadLineAsync(ct);
        await fixture.StandardOutput.ReadLineAsync(ct);
        var pin=await fixture.StandardOutput.ReadLineAsync(ct);
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch<bool>(async ()=>{
            var window=new MainWindow(new Settings(),()=>{});
            var prefs=(Settings)typeof(Shell).GetField("prefs",BindingFlags.Instance|BindingFlags.NonPublic)!.GetValue(window)!;
            prefs.Remember=false;
            prefs.Pins["127.0.0.1:"+port]=pin!;
            window.Show();
            Button? Find(string name)=>window.GetVisualDescendants().OfType<Button>().FirstOrDefault(c=>AutomationProperties.GetName(c)==name);
            void Click(string name){
                window.UpdateLayout();
                Assert.NotNull(Find(name));
                Find(name)!.RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                window.UpdateLayout();
            }
            void Fill(string label,string text)=>window.GetVisualDescendants().OfType<TextBox>()
                .First(c=>AutomationProperties.GetName(c)==label).Text=text;
            Click("Обслуживание");Click("Проверить службы");Click("Один сервер");
            Fill("IP-адрес","127.0.0.1");Fill("Порт SSH",port!);Fill("Пароль","fixture");
            Click("Подключиться");
            for(int i=0;i<200 && Find("Отмена")!=null;i++){await Task.Delay(25,ct);window.UpdateLayout();}
            if(role=="panel"){
                Assert.NotNull(Find("Проверить"));
                Click("Назад");
                Assert.NotNull(Find("Открыть панель"));
                Click("Журнал");Click("Обслуживание");
                Assert.NotNull(Find("Открыть панель"));
                Click("Создать копию");
                Assert.NotNull(Find("Назад"));
            }else{
                Assert.Contains(window.GetVisualDescendants().OfType<TextBlock>(),c=>c.Text?.Contains("панель не найдена")==true);
                Assert.Null(Find("Проверить DNS и порты"));
            }
            window.Close();
            return true;
        },ct);
        await fixture.WaitForExitAsync(ct);Assert.True(fixture.ExitCode==0,await fixture.StandardError.ReadToEndAsync(ct));
    }
    [Fact]public async Task MenuQuitHonoursBusyState()
    {
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch<bool>(async ()=>{
            const BindingFlags flags=BindingFlags.Instance|BindingFlags.NonPublic;
            // Exercise the same close path Avalonia's desktop lifetime calls for Quit.
            var close=typeof(Window).GetMethod("CloseCore",flags,null,[typeof(WindowCloseReason),typeof(bool),typeof(bool)],null)!;
            void Quit(Window window)=>close.Invoke(window,[WindowCloseReason.ApplicationShutdown,false,false]);
            static void Click(Window dialog,string label)
            {
                dialog.UpdateLayout();
                dialog.GetVisualDescendants().OfType<Button>().Single(c=>AutomationProperties.GetName(c)==label)
                    .RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
            }
            var idle=new MainWindow(new Settings(),()=>{});idle.Show();Quit(idle);Assert.False(idle.IsVisible);
            var active=new MainWindow(new Settings(),()=>{});active.Show();
            typeof(Shell).GetField("busy",flags)!.SetValue(active,true);
            Quit(active);
            if(!OperatingSystem.IsMacOS()){Assert.False(active.IsVisible);return true;}
            var prompt=Assert.Single(active.OwnedWindows);
            Assert.True(active.IsVisible);Quit(active);
            Assert.Same(prompt,Assert.Single(active.OwnedWindows));
            Click(prompt,"Отмена");
            var pending=typeof(MainWindow).GetField("closePromptOpen",flags)!;
            for(int i=0;i<100 && (bool)pending.GetValue(active)!;i++)await Task.Delay(5);
            Assert.False((bool)pending.GetValue(active)!);
            Assert.True(active.IsVisible);Assert.Empty(active.OwnedWindows);
            Quit(active);Click(Assert.Single(active.OwnedWindows),"Закрыть");
            for(int i=0;i<100 && active.IsVisible;i++)await Task.Delay(5);
            Assert.False(active.IsVisible);
            return true;
        },default);
    }
    [Theory]
    [InlineData(2752,1032,1440,900)]
    [InlineData(1440,820,1353,770)]
    [InlineData(1024,640,962,590)]
    [InlineData(800,500,752,450)]
    [InlineData(0,0,1060,682)]
    public void MacInitialSizeFitsWorkArea(double availableWidth,double availableHeight,double expectedWidth,double expectedHeight)
    {
        Assert.Equal(new Size(expectedWidth,expectedHeight),MainWindow.MacInitialSize(new(availableWidth,availableHeight)));
    }
    [Fact]public async Task MacRetinaOpenedPreservesInitialSize()
    {
        if(!OperatingSystem.IsMacOS())return;
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch(()=>{
            var window=new MainWindow(new Settings(),()=>{});
            window.SetMacInitialSize(new(2752,1032));
            window.Show();window.UpdateLayout();
            try{
                Assert.Equal(1440,window.Width);Assert.Equal(900,window.Height);
                // Opened uses this exact method. AppKit reports work area in points;
                // multiplying its rendering resolution by 2 is not a second desktop conversion.
                window.ClampOpenedHeight(new PixelRect(0,0,2752,1032),2);
                // A 1246-point work area divided by 2 then minus 50 is the native
                // smoke failure (573 points); a correct initial size stays at 900.
                window.ClampOpenedHeight(new PixelRect(0,0,2752,1246),2);
                Assert.Equal(1440,window.Width);Assert.Equal(900,window.Height);
                Assert.True(window.CanResize);Assert.Equal(WindowState.Normal,window.WindowState);
            }finally{window.Close();}
        },default);
    }
    [Fact]public async Task MacSmallDisplayKeepsControlsAccessible()
    {
        if(!OperatingSystem.IsMacOS())return;
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch(()=>{
            var window=new MainWindow(new Settings(),()=>{});
            window.SetMacInitialSize(new(800,500));
            typeof(MainWindow).GetMethod("Draw",BindingFlags.Instance|BindingFlags.NonPublic)!.Invoke(window,null);
            Assert.Equal(752,window.Width);Assert.Equal(450,window.Height);
            Assert.True(window.MinWidth<=window.Width);Assert.True(window.MinHeight<=window.Height);
            Assert.True(window.CanResize);Assert.Equal(WindowState.Normal,window.WindowState);
            window.Show();window.UpdateLayout();
            try{
                var scroll=window.GetVisualDescendants().OfType<ScrollViewer>()
                    .Single(c=>c.HorizontalScrollBarVisibility==Avalonia.Controls.Primitives.ScrollBarVisibility.Auto);
                Assert.True(scroll.Extent.Width>scroll.Viewport.Width);
                Assert.Contains(window.GetVisualDescendants().OfType<Button>(),b=>AutomationProperties.GetName(b)=="Проверить подключение");
            }finally{window.Close();}
        },default);
    }
    [Fact]public async Task MacUnifiedTitlebarFollowsThemeAndDecorationInsets()
    {
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch(()=>{
            var prefs=new Settings();
            var window=new MainWindow(prefs,()=>{});
            window.Show();window.UpdateLayout();
            try{
                if(!OperatingSystem.IsMacOS()){
                    Assert.False(window.ExtendClientAreaToDecorationsHint);
                    Assert.DoesNotContain(window.GetVisualDescendants().OfType<Border>(),c=>c.Name=="RelayMacTitleBar");
                    return;
                }
                Assert.True(window.ExtendClientAreaToDecorationsHint);
                Assert.Equal(Avalonia.Platform.ExtendClientAreaChromeHints.SystemChrome,window.ExtendClientAreaChromeHints);
                Assert.Equal(SystemDecorations.Full,window.SystemDecorations);
                Assert.True(window.CanResize);Assert.True(window.CanMaximize);Assert.True(window.CanMinimize);
                // Emulate the native decoration metric in headless (no AppKit).
                var inset=typeof(Window).GetProperty(nameof(Window.WindowDecorationMargin))!;
                Border Chrome()=>window.GetVisualDescendants().OfType<Border>().Single(c=>c.Name=="RelayMacTitleBar");
                inset.SetValue(window,new Thickness());window.UpdateLayout();
                Assert.Equal(28,Chrome().Bounds.Height);
                inset.SetValue(window,new Thickness(0,34,0,0));window.UpdateLayout();
                void Check(Avalonia.Media.Color expectedFg,Avalonia.Media.Color expectedBg)
                {
                    var chrome=Chrome();
                    Assert.False(chrome.IsHitTestVisible);Assert.True(chrome.ClipToBounds);
                    Assert.Equal(34,chrome.Bounds.Height);
                    var title=Assert.IsType<TextBlock>(chrome.Child);Assert.Equal(window.Title,title.Text);
                    Assert.Equal(expectedFg,Assert.IsAssignableFrom<Avalonia.Media.ISolidColorBrush>(title.Foreground).Color);
                    Assert.Equal(expectedBg,Assert.IsAssignableFrom<Avalonia.Media.ISolidColorBrush>(window.Background).Color);
                    var button=window.GetVisualDescendants().OfType<Button>().Single(c=>AutomationProperties.GetName(c)=="Установка");
                    Assert.True(button.TranslatePoint(default,window)!.Value.Y>=34);
                }
                Check(Avalonia.Media.Color.Parse("#e8e4d9"),Avalonia.Media.Color.Parse("#101010"));
                window.GetVisualDescendants().OfType<Button>().Single(c=>AutomationProperties.GetName(c)=="Сменить тему")
                    .RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                window.UpdateLayout();
                Check(Avalonia.Media.Color.Parse("#191918"),Avalonia.Media.Color.Parse("#f5f2eb"));
                window.WindowState=WindowState.FullScreen;
                inset.SetValue(window,new Thickness());window.UpdateLayout();
                Assert.Equal(0,Chrome().Bounds.Height);
                window.WindowState=WindowState.Normal;window.UpdateLayout();
                Assert.Equal(28,Chrome().Bounds.Height);
            }finally{window.Close();}
        },default);
    }
    [Fact]public async Task DesktopScreens()
    {
        using var session=HeadlessUnitTestSession.StartNew(typeof(Tests));
        await session.Dispatch(()=>{
            void Shot(Window window,string name){
                using var frame=window.CaptureRenderedFrame();
                Assert.NotNull(frame);
                var dir=Environment.GetEnvironmentVariable("RELAY_SHOTS");if(dir!=null)frame.Save(Path.Combine(dir,name+".png"));
            }
            var window=new MainWindow(new Settings(),()=>{});window.Show();
            void Click(string name){
                window.UpdateLayout();
                var b=window.GetVisualDescendants().OfType<Button>().First(c=>AutomationProperties.GetName(c)==name);
                b.RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                window.UpdateLayout();
            }
            bool HasButton(string name)=>window.GetVisualDescendants().OfType<Button>().Any(c=>AutomationProperties.GetName(c)==name);
            Click("Обслуживание");
            Assert.True(HasButton("Проверить версию"));
            Assert.True(HasButton("Создать копию"));
            Assert.True(HasButton("Проверить службы"));
            Assert.False(HasButton("Открыть панель"));
            Shot(window,"maintenance");
            Click("Проверить службы");
            Click("Один сервер");
            Assert.True(HasButton("Подключиться"));
            Click("Подключиться");
            Assert.True(HasButton("Повторить проверку"));
            Click("Назад");
            Assert.True(HasButton("Проверить службы"));
            Click("Подключить сервер");
            Click("Каскад");
            Click("Журнал");
            Click("Назад");
            Assert.True(HasButton("Подключиться"));
            Shot(window,"service-connect");
            Click("Установка");
            Assert.True(HasButton("Проверить подключение"));
            Shot(window,"connect");Click("Один сервер");Shot(window,"single");Click("Каскад");window.UpdateLayout();Click("SSH-ключ");Shot(window,"key");
            const BindingFlags flags=BindingFlags.Instance|BindingFlags.NonPublic;
            var type=window.GetType();var page=type.GetField("page",flags)!;
            foreach(string screen in new[]{"Options","Settings","Log"}){
                type.GetMethod("Go",flags)!.Invoke(window,[Enum.Parse(page.FieldType,screen)]);Shot(window,screen);
                if(screen=="Settings"){
                    var descriptions=window.GetVisualDescendants().OfType<TextBlock>().Select(c=>c.Text).ToArray();
                    Assert.Contains(OperatingSystem.IsMacOS()?"Для приложения":"Для приложения и установщика",descriptions);
                    Assert.Contains(OperatingSystem.IsMacOS()?"Для обновления замените приложение версией из нового DMG.":"Для обновления приложения запустите новую версию Setup.",descriptions);
                    if(OperatingSystem.IsMacOS())Assert.DoesNotContain("Для обновления приложения запустите новую версию Setup.",descriptions);
                }
            }
            window.Close();
            if(!OperatingSystem.IsWindows())return;var setup=new Setup(false,new Settings());setup.Show();Shot(setup,"setup");setup.Close();
        },default);
    }
}





