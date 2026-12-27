using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform;
using Avalonia.Styling;
using Avalonia.Automation;
using Avalonia.Controls.Shapes;
using Avalonia.Input;
using System.Net.Sockets;

namespace AutoTurnRelay;

internal partial class Shell : Window
{
    protected readonly Settings prefs;
    protected static FontFamily Sans=new("avares://AutoTurnRelay/Fonts#Inter"), Mono=new("avares://AutoTurnRelay/Fonts#JetBrains Mono");
    protected static IBrush Hex(string color)=>Brush.Parse("#"+color);
    protected IBrush Bg=>Hex(prefs.Light?"f5f2eb":"101010");
    protected IBrush CardColor=>Hex(prefs.Light?"eeebe4":"181818");
    protected IBrush Fg=>Hex(prefs.Light?"191918":"e8e4d9");
    protected IBrush Muted=>Hex(prefs.Light?"68645d":"aaa79f");
    protected IBrush Line=>Hex(prefs.Light?"d5d0c7":"353535");
    protected IBrush Red=>Hex(prefs.Light?"cf332d":"f0443e");
    protected IBrush Alert=>Hex(prefs.Light?"b92420":"ff827c");
    protected IBrush Green=>Hex(prefs.Light?"296744":"8cdbad");
    protected IBrush Raised=>Hex(prefs.Light?"e4ded5":"242220");
    protected IBrush OnRed=>prefs.Light?Brushes.White:Bg;
    protected string error="";
    protected bool busy;
    Border? macTitlebar;
    protected const string BrandName="AutoTurn Relay";
    protected Shell(Settings? settings=null)
    {
        prefs=settings??Settings.Load();
        Title=BrandName;
        Icon=new WindowIcon(AssetLoader.Open(new Uri("avares://AutoTurnRelay/app.ico")));
        FontFamily=Sans; FontWeight=FontWeight.Medium;
        WindowStartupLocation=WindowStartupLocation.CenterScreen;
        Width=1060; Height=682; MinWidth=826; MinHeight=545;
        if(OperatingSystem.IsMacOS() && this is MainWindow){
            // Preserve AppKit chrome and traffic lights. Only its background
            // becomes the same extended client surface as the app header.
            ExtendClientAreaChromeHints=ExtendClientAreaChromeHints.SystemChrome;
            ExtendClientAreaToDecorationsHint=true;
        }
        if(prefs.ReadError)error="Не удалось прочитать настройки. Проверьте "+Settings.Folder;
        Opened+=(_,_)=>{
            if(Screens.ScreenFromWindow(this) is { } screen)ClampOpenedHeight(screen.WorkingArea,RenderScaling);
        };
    }
    protected override void OnPropertyChanged(AvaloniaPropertyChangedEventArgs change)
    {
        base.OnPropertyChanged(change);
        if(macTitlebar!=null && (change.Property==WindowDecorationMarginProperty || change.Property==WindowStateProperty))
            macTitlebar.Height=MacTitlebarHeight(WindowDecorationMargin,WindowState);
    }
    internal static double MacTitlebarHeight(Thickness decoration,WindowState state)
        =>state==WindowState.FullScreen?0:decoration.Top>0?decoration.Top:28;
    internal void ClampOpenedHeight(PixelRect workArea,double renderScaling)
    {
        // MainWindow already fits the native macOS working area before Show.
        // Avalonia.Native screen coordinates are logical points (Scaling=1);
        // RenderScaling is the backing scale and must not shrink a Retina window again.
        if(OperatingSystem.IsMacOS() && this is MainWindow)return;
        var h=workArea.Height/renderScaling;
        if(Height>h-50){Height=h-50;Position=new PixelPoint(Position.X,workArea.Y+8);}
    }

    protected static readonly Dictionary<string,string> Paths=new(){
        ["entry"]="M2 3H22V10H2Z M2 14H22V21H2Z M6 6.5h1 M6 17.5h1 M17 6.5h1 M17 17.5h1",
        ["exit"]="M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M2 12h20 M12 2c-6 4-6 16 0 20 6-4 6-16 0-20",
        ["pair"]="M2 4h8v6H2z M14 14h8v6h-8z M6 10v7h5 M18 14V7h-5",
        ["single"]="M3 5h18v14H3z M7 15h3 M14 15h3",
        ["log"]="M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h3",
        ["refresh"]="M20 5v5h-5 M4 19v-5h5 M19.5 10A8 8 0 0 0 5 7 M4.5 14A8 8 0 0 0 19 17",
        ["theme"]="M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
        ["settings"]="M4 7h3m4 0h9M4 17h10m4 0h2 M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0 M18 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0",
        ["lock"]="M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
        ["eye"]="M2 12Q12-4 22 12 12 28 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
        ["folder"]="M3 5h7l2 3h9v11H3Z",
        ["arrow"]="M4 12h16m-6-6 6 6-6 6",
        ["up"]="M5 19 19 5H6 M19 5v13"
    };

    protected Control Glyph(string name,IBrush color,double size=18)=>new Viewbox{
        Width=size,Height=size,Child=new Canvas{Width=24,Height=24,Children={
            new Avalonia.Controls.Shapes.Path{Data=Geometry.Parse(Paths[name]),Stroke=color,StrokeThickness=1.7,
                StrokeLineCap=PenLineCap.Round,StrokeJoin=PenLineJoin.Round}}}};
    protected TextBlock Txt(string text,double size=14,IBrush? color=null,bool mono=false)=>new(){
        Text=text,FontSize=size,FontFamily=mono?Mono:Sans,Foreground=color??Fg,
        FontWeight=FontWeight.Medium,TextWrapping=TextWrapping.Wrap,VerticalAlignment=VerticalAlignment.Center};
    protected static Grid GridOf(string sizes,params Control[] children)
    {
        var g=new Grid{ColumnDefinitions=new ColumnDefinitions(sizes)};
        for(int i=0;i<children.Length;i++){Grid.SetColumn(children[i],i);g.Children.Add(children[i]);}
        return g;
    }
    protected static StackPanel V(double gap,params Control[] items)
    {
        var view=new StackPanel{Spacing=gap};foreach(var i in items)view.Children.Add(i);return view;
    }
    protected static StackPanel H(double gap,params Control[] items)
    {
        var view=V(gap,items);view.Orientation=Orientation.Horizontal;view.VerticalAlignment=VerticalAlignment.Center;return view;
    }
    protected static Border Pad(Control c,double x,double y)=>new(){Child=c,Padding=new Thickness(x,y)};
    protected Border Box(Control c,double x=23,double y=22,IBrush? border=null,int radius=19)=>new(){
        Child=c,Padding=new Thickness(x,y),Background=CardColor,BorderBrush=border??Line,BorderThickness=new(1),CornerRadius=new(radius)};
    protected Border Divider()=>new(){Height=1,Background=Line};
    protected Control Rows(params Control[] items)
    {
        var view=V(0);
        foreach(var i in items){if(view.Children.Count>0)view.Children.Add(Divider());view.Children.Add(Pad(i,0,13));}
        return Box(view,22,6);
    }
    protected Control Row(string label,string description,Control right)
    {
        var left=V(4,Txt(label,16));
        left.VerticalAlignment=VerticalAlignment.Center;
        if(description!="")left.Children.Add(Txt(description,13,Muted));
        var g=GridOf("*,Auto",left,right);g.MinHeight=35;g.ColumnSpacing=14;return g;
    }
    protected Control Brand()
    {
        var mark=new UniformGrid{Rows=3,Columns=3,Width=24,Height=24,RenderTransform=new RotateTransform(-6)};
        for(int i=0;i<9;i++)mark.Children.Add(new Border{Background=i==4?Brushes.Transparent:Red,Margin=new(1)});
        return H(13,mark,H(0,Txt("AUTO",23),Txt("TURN_",23,Red)),new Border{Width=1,Height=22,Background=Line},Txt("Relay",14,Muted,true));
    }
    protected Control Hero(string section,string name,Control? right=null,double size=46)
    {
        var k=Txt("[ "+section+" ]",12,Red,true);k.LetterSpacing=1.4;
        var t=Txt(name+".",size);t.FontWeight=FontWeight.Black;
        var u=Txt("_",size,Red);u.FontWeight=FontWeight.Black;
        var g=GridOf("*,Auto",V(8,k,H(0,t,u)),right??new Border());
        if(right!=null)right.VerticalAlignment=VerticalAlignment.Bottom;
        return g;
    }
    protected Button ButtonOf(Control view,Action call,string label,IBrush? bg=null,IBrush? border=null,double height=44,double pad=15)
    {
        var b=new Button{Content=view,Height=height,VerticalAlignment=VerticalAlignment.Center,BorderBrush=border??Line,
            Background=bg??CardColor,Padding=new Thickness(pad,0)};
        AutomationProperties.SetName(b,label);
        b.Click+=(_,_)=>{try{call();}catch(Exception ex){Fail(ex);}};
        return b;
    }
    protected Button Btn(string label,Action call,bool primary=false,string icon="",bool small=false)
    {
        var color=primary?OnRed:Fg;
        var content=H(13,Txt(label,small?13:14,color,true));
        if(icon!="")content.Children.Add(Glyph(icon,color));
        return ButtonOf(content,call,label,primary?Red:CardColor,primary?Red:Line,small?38:48,small?14:20);
    }
    protected Button Flat(string label,string icon,bool active,Action call,string? accessible=null)
    {
        var c=H(8);
        if(icon!="")c.Children.Add(Glyph(icon,active?Red:Muted,19));
        else if(active)c.Children.Add(new Border{Width=6,Height=6,Background=Red});
        if(label!="")c.Children.Add(Txt(label,icon==""?13:14,active?Fg:Muted));
        var b=ButtonOf(c,call,accessible??label,active?Raised:Brushes.Transparent,Brushes.Transparent,
            icon==""?36:40,label==""?10:icon==""?7:12);
        if(accessible!=null)ToolTip.SetTip(b,accessible);
        return b;
    }
    protected Control Toggle(string label,bool value,Action change)
    {
        var b=ButtonOf(new Border{Width=15,Height=15,CornerRadius=new(8),Background=value?OnRed:Muted,
            HorizontalAlignment=value?HorizontalAlignment.Right:HorizontalAlignment.Left},change,label+(value?" включено":" выключено"),
            value?Red:Line,Brushes.Transparent,24,4);
        b.Width=42;b.MinHeight=0;b.HorizontalContentAlignment=HorizontalAlignment.Stretch;return b;
    }
    protected Control Badge(string value,IBrush? color=null)=>H(7,new Border{Width=7,Height=7,Background=color??Muted},Txt(value,12,color??Muted,true));
    protected Control Notice(string msg,bool bad=false)=>Box(Txt(msg,13,bad?Alert:Muted,true),16,14,bad?Alert:null,13);
    protected void Layout(Control head,Control body,Control left,Control right)
    {
        RequestedThemeVariant=prefs.Light?ThemeVariant.Light:ThemeVariant.Dark;
        Background=Bg;Foreground=Fg;
        var grid=new Grid{RowDefinitions=new("Auto,1,*,Auto,1,Auto")};
        var inset=MinWidth<730?26:34;
        var bar=GridOf("*,Auto",left,right);bar.ColumnSpacing=12;
        Control[] rows=[Pad(head,inset,15),Divider(),new ScrollViewer{Content=Pad(body,inset,24)},
            error==""?new Border():Pad(new ScrollViewer{MaxHeight=104,Content=Notice(error,true)},inset,8),
            Divider(),Pad(bar,inset,18)];
        for(int i=0;i<rows.Length;i++){Grid.SetRow(rows[i],i);grid.Children.Add(rows[i]);}
        // On very small Macs the window itself must fit; retain the normal minimum
        // content width with a horizontal scrollbar instead of hiding controls.
        Control view=grid;
        if(OperatingSystem.IsMacOS() && this is MainWindow && MinWidth<826){
            grid.MinWidth=826;
            view=new ScrollViewer{Content=grid,HorizontalScrollBarVisibility=ScrollBarVisibility.Auto,
                VerticalScrollBarVisibility=ScrollBarVisibility.Disabled,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        }
        Content=OperatingSystem.IsMacOS() && this is MainWindow?MacUnifiedHeader(view):view;
    }
    Control MacUnifiedHeader(Control view)
    {
        // Keep content below the live native titlebar inset (zero in fullscreen).
        // Avalonia hides the system title with extended chrome, so retain the
        // actual Window.Title as a noninteractive centered label. A blank hit
        // region lets native chrome handle dragging and double-click.
        var title=Txt(Title??BrandName,13,Fg);
        title.HorizontalAlignment=HorizontalAlignment.Center;
        title.TextTrimming=TextTrimming.CharacterEllipsis;
        title.TextWrapping=TextWrapping.NoWrap;
        title.Margin=new(92,0);
        macTitlebar=new Border{Name="RelayMacTitleBar",Child=title,IsHitTestVisible=false,ClipToBounds=true,
            Height=MacTitlebarHeight(WindowDecorationMargin,WindowState)};
        var root=new Grid{RowDefinitions=new("Auto,*")};
        Grid.SetRow(view,1);root.Children.Add(macTitlebar);root.Children.Add(view);
        return root;
    }
    protected virtual void Draw(){}
    // Problem may contain free-form text returned by the SSH bridge. Only fixed,
    // reviewed messages may be copied from that channel into the local history.
    static string JournalProblem(string message)
    {
        int split=message.IndexOf(" · ",StringComparison.Ordinal);
        if(split>0 && System.Net.IPAddress.TryParse(message[..split],out var ip) && ip.ToString()==message[..split])
            message=message[(split+3)..];
        if(message.Contains("neither GOMODCACHE nor GOPATH is set",StringComparison.Ordinal))
            return "Для Go на VPS не настроен кэш модулей (GOMODCACHE/GOPATH).";
        if(message.StartsWith("Не выполнено: go (код ",StringComparison.Ordinal))
            return "Сбой команды Go. Проверьте /var/log/relay-panel-install.log на VPS.";
        return message switch{
            "Сначала проверьте сопряжение." or "Не завершено сопряжение узлов." or "Пара не подтверждена." or
            "Сопряжение изменилось. Проверьте выход в панели." or "Включите каскад в панели." or "Каскад не включён." or
            "Состояние сервера изменилось. Повторите подключение." or "Установка ещё не завершена." or
            "Сначала завершите установку." or "Сначала завершите восстановление панели в консоли." or
            "Проверьте службы выхода и мониторинга." or "Проверьте службы выходного узла." or
            "Служба выхода не работает." or "Панель не найдена." or "Публичный ключ выхода не совпадает." or
            "Выход настроен для другой пары. Ключи не заменены." or "Для каскада нужны два разных VPS." or
            "На месте входа указан выходной VPS." or "Второй VPS уже используется как вход." or
            "Нет ответа от VPS. Проверьте соединение." or "Изменилась роль VPS." or "Не подтверждена версия панели." or
            "Изменился номер операции. Проверьте сервер заново." or
            "Ошибка системной команды. Проверьте службы и журнал установки на VPS." or
            "Установщик уже запущен. Дождитесь окончания." or
            "VPS не смог загрузить панель с codeload.github.com. Проверьте DNS и доступ к GitHub." => message,
            _=>"Ошибка проверки или выполнения на VPS. Подробности смотрите на экране операции и в журнале VPS."};
    }
    protected static string FailureText(Exception ex,bool journal=false)=>ex switch{
        Lost when journal=>"Связь с VPS потеряна. Этап мог продолжиться на сервере; проверьте его состояние.",
        Problem=>journal?JournalProblem(ex.Message):ex.Message,
        OperationCanceledException=>"Ожидание остановлено. Если задача запущена на VPS, она продолжится.",
        HttpRequestException=>"Не удалось получить версию панели с GitHub. Проверьте сеть и лимит API.",
        SocketException=>"Сервер недоступен. Проверьте сеть.",
        TimeoutException=>"Истекло время ожидания. Проверьте соединение и состояние VPS.",
        IOException or UnauthorizedAccessException=>"Нет доступа к файлу или он занят. Проверьте путь и права.",
        _=>"Операция не завершена ("+ex.GetType().Name+"). Подключитесь повторно."};
    protected void Fail(Exception ex,string warning="")
    {
        error=FailureText(ex)+warning;Draw();
    }
    protected async void Safe(Func<Task> action)
    {
        try{await action();}
        catch(Exception ex){Fail(ex);}
    }
    protected async Task<bool> Dialog(string title,string detail,string ok="Закрыть",bool confirm=false,bool secret=false)
    {
        var dlg=new Window{Title=BrandName,Width=540,SizeToContent=SizeToContent.Height,MaxHeight=540,
            CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner,Background=Bg,Icon=Icon,FontFamily=Sans};
        var buttons=H(10);buttons.HorizontalAlignment=HorizontalAlignment.Right;
        if(confirm)buttons.Children.Add(Btn("Отмена",()=>dlg.Close(false)));
        var text=new SelectableTextBlock{Text=detail,FontFamily=Mono,FontSize=14,TextWrapping=TextWrapping.Wrap,Foreground=Fg};
        if(secret)buttons.Children.Add(Btn("Копировать",()=>Safe(async()=>await Clipboard!.SetTextAsync(detail))));
        buttons.Children.Add(Btn(ok,()=>dlg.Close(true),true));
        dlg.Content=Pad(V(18,Txt(title,23),new ScrollViewer{Content=text,MaxHeight=315},buttons),25,25);
        return await dlg.ShowDialog<bool>(this);
    }
}

