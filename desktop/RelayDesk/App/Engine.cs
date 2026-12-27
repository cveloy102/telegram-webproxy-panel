using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Renci.SshNet;
using Renci.SshNet.Common;

namespace AutoTurnRelay;

internal class Problem(string message) : Exception(message);
internal sealed class Lost(string message) : Problem(message);

internal sealed class Credentials
{
    public string Ip = "", Port = "22", Login = "root", Password = "", KeyFile = "", Passphrase = "";
    public bool UseKey;
    public string Address => $"{Ip}:{Port}";
    public void Validate()
    {
        Ip=Ip.Trim(); Login=Login.Trim();
        if (!IPAddress.TryParse(Ip,out var ip) || ip.AddressFamily!=AddressFamily.InterNetwork || ip.ToString()!=Ip)
            throw new Problem("Укажите IPv4 в формате 192.0.2.14.");
        if (!ushort.TryParse(Port,out var port) || port==0) throw new Problem("Порт SSH должен быть от 1 до 65535.");
        Port=port.ToString();
        if (Login.Length==0 || Login.Any(char.IsControl)) throw new Problem("Укажите логин SSH.");
        if (UseKey && (!Path.IsPathFullyQualified(KeyFile) || !File.Exists(KeyFile))) throw new Problem("Выберите приватный ключ.");
        if (!UseKey && Password.Length==0) throw new Problem("Введите пароль SSH.");
    }
}

internal record Job(string Id="", string Task="", bool Running=false, string Message="", string Error="");
internal record Host(string Identity="", string Role="new", string Domain="", string Ip="", string Phase="",
    string Version="",string Revision="",string ExitIp="",int Port=0,string Name="",string PublicKey="",string Peer="",
    bool Enabled=false, string[]? Components=null,int Ram=0,int Disk=0,Job? Job=null)
{
    public string Summary => $"{Ram} МБ ОЗУ · {Disk/1024.0:0.#} ГБ свободно";
}
internal record Part(string Domain,int Port);
internal record Config(string Mode,string Domain,string Email,string Ip,string ExitIp,string Name,int Port,Dictionary<string,Part> Parts);
internal record Release(string Revision,string Version,string Date)
{
    static readonly HttpClient Http = new(){Timeout=TimeSpan.FromSeconds(25),DefaultRequestHeaders={{"User-Agent","AutoTurn-Relay/0.1"}}};
    public static async Task<Release> Latest(CancellationToken ct)
    {
        const string repo="cveloy102/telegram-webproxy-panel";
        using var info=JsonDocument.Parse(await Http.GetStringAsync($"https://api.github.com/repos/{repo}/commits/main",ct));
        var sha=info.RootElement.GetProperty("sha").GetString()!;
        if(!Regex.IsMatch(sha,"^[0-9a-f]{40}$")) throw new Problem("Некорректная версия GitHub.");
        var text=await Http.GetStringAsync($"https://raw.githubusercontent.com/{repo}/{sha}/installer.py",ct);
        var match=Regex.Match(text,@"(?m)^VERSION='([0-9]+\.[0-9]+\.[0-9]+)'");
        if(!match.Success)throw new Problem("Неизвестный формат установщика панели.");
        return new(sha,match.Groups[1].Value,info.RootElement.GetProperty("commit").GetProperty("committer").GetProperty("date").GetString()!);
    }
}
internal interface INode : IDisposable
{
    string Ip {get;}
    Host State {get;set;}
    Task<T> Call<T>(object request,CancellationToken ct);
}
internal interface IConnectionNode : INode
{
    bool Connected {get;}
    string Key {get;}
    Task Connect(string? pin,CancellationToken ct);
}
internal sealed class Node(Credentials c) : IConnectionNode
{
    static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web);
    static readonly string Script=ReadResource("bridge.py");
    public static string ReadResource(string suffix)
    {
        var asm=typeof(Node).Assembly;
        using var reader=new StreamReader(asm.GetManifestResourceStream(asm.GetManifestResourceNames().Single(n=>n.EndsWith(suffix)))!);
        return reader.ReadToEnd();
    }
    public Host State {get;set;}=new();
    public string Ip=>c.Ip;
    public string Key {get;private set;}="";
    SshClient? client;
    public bool Connected=>client?.IsConnected==true;
    PrivateKeyFile? file;
    sealed class KeySource(PrivateKeyFile key) : IPrivateKeySource
    {
        public IReadOnlyCollection<Renci.SshNet.Security.HostAlgorithm> HostKeyAlgorithms {get;}=
            key.HostKeyAlgorithms.Where(h=>h.Name!="ssh-rsa").OrderByDescending(h=>h.Name=="rsa-sha2-512").ToArray();
        public void Dispose()=>key.Dispose();
    }
    public void Dispose(){client?.Dispose();file?.Dispose();client=null;file=null;}

    public async Task Connect(string? pin,CancellationToken ct)
    {
        Dispose();
        Key="";
        if(pin!=null && c.UseKey)
        {
            try {file=await Task.Run(()=>string.IsNullOrEmpty(c.Passphrase)?new PrivateKeyFile(c.KeyFile):new PrivateKeyFile(c.KeyFile,c.Passphrase),ct);}
            catch(Exception e) when(e is not OperationCanceledException){throw new Problem("Не удалось открыть ключ. Проверьте формат OpenSSH/PEM и пароль ключа.");}
        }
        AuthenticationMethod auth=file!=null?new PrivateKeyAuthenticationMethod(c.Login,new KeySource(file)):
            new PasswordAuthenticationMethod(c.Login,pin==null?"":c.Password);
        var connection=new ConnectionInfo(c.Ip,int.Parse(c.Port),c.Login,auth){Timeout=TimeSpan.FromSeconds(15)};
        client=new SshClient(connection){KeepAliveInterval=TimeSpan.FromSeconds(20)};
        client.HostKeyReceived+=(_,e)=>{
            Key="SHA256:"+e.FingerPrintSHA256;
            e.CanTrust=pin!=null && pin==Key;
        };
        try{await client.ConnectAsync(ct);}
        catch(Exception) when(Key!="" && pin==null){Dispose();return;}
        catch(Exception) when(Key!="" && Key!=pin){throw new Problem("Ключ SSH изменился. Вход заблокирован.\nБыло "+pin+"\nСейчас "+Key);}
        catch(SshAuthenticationException){throw new Problem("Отказ во входе. Проверьте логин и "+(c.UseKey?"ключ SSH.":"пароль."));}
        catch(SocketException){throw new Lost("Нет ответа SSH. Проверьте IP, порт и firewall.");}
        catch(SshException){throw new Lost("Не удалось установить SSH-соединение. Проверьте порт и разрешённые способы входа.");}
        if(pin==null || pin!=Key)throw new Problem("Не удалось сверить ключ SSH.");
    }

    // Only the fixed bootstrap goes into argv. Both the script and JSON request are piped over SSH.
    const string Command = """
        prefix=''
        if [ "$(id -u)" != 0 ]; then sudo -n true 2>/dev/null || exit 77; prefix='sudo -n'; fi
        test -x /usr/bin/python3 || exit 78
        exec $prefix /usr/bin/python3 -I -B -c 'import json,sys;code,q=json.load(sys.stdin);exec(code);dispatch(q,code)'
        """;
    public async Task<T> Call<T>(object request,CancellationToken ct)
    {
        if(client?.IsConnected!=true)throw new Lost("SSH отключён.");
        try
        {
            using var command=client.CreateCommand(Command.Replace("\r",""));
            command.CommandTimeout=TimeSpan.FromMinutes(4);
            var run=command.ExecuteAsync(ct);
            using(var input=command.CreateInputStream())
            {
                var payload=JsonSerializer.SerializeToUtf8Bytes(new object[]{Script,request},Json);
                await input.WriteAsync(payload,ct);
            }
            await run;
            if(command.ExitStatus==77)throw new Problem("Требуется root или пользователь с sudo без пароля.");
            if(command.ExitStatus==78)throw new Problem("Установите python3 на VPS.");
            if(command.ExitStatus!=0)throw new Problem("Не удалось запустить Python на VPS. Проверьте sudo и версию Ubuntu.");
            using var data=JsonDocument.Parse(command.Result);
            if(data.RootElement.TryGetProperty("error",out var error) && !string.IsNullOrEmpty(error.GetString()))
                throw new Problem(error.GetString()!);
            return data.RootElement.Deserialize<T>(Json)??throw new Problem("Пустой ответ VPS.");
        }
        catch(Exception ex) when(ex is SshException or IOException or SocketException or ObjectDisposedException or TimeoutException)
        { throw new Lost("Нет ответа от VPS. Проверьте соединение."); }
        catch(JsonException){throw new Problem("Неожиданный ответ SSH. Проверьте вывод профиля оболочки и версию Ubuntu.");}
    }
}

internal sealed class Deployment(INode entry,INode? exit,Config config,Release release,Action<string> report)
{
    public static void CheckPair(INode a,INode? b)
    {
        Host x=a.State;
        if(x.Role=="exit")throw new Problem("На месте входа указан выходной VPS.");
        if(b==null)
        {
            if(x.ExitIp!="")throw new Problem("Обнаружен каскад. Укажите также выход "+x.ExitIp+".");
            return;
        }
        Host y=b.State;
        if(a.Ip==b.Ip || x.Identity==y.Identity)throw new Problem("Для каскада нужны два разных VPS.");
        if(y.Role=="panel" || y.ExitIp!="")throw new Problem("Второй VPS уже используется как вход.");
        if(x.ExitIp!="" && x.ExitIp!=b.Ip)throw new Problem("Вход привязан к другому выходу — "+x.ExitIp);
        if(y.Role=="exit" && (x.PublicKey=="" || x.PublicKey!=y.Peer || x.Port!=y.Port || y.PublicKey==""))
            throw new Problem("Выход настроен для другой пары. Ключи не заменены.");
        if(x.Peer!="" && (x.Peer!=y.PublicKey || y.Role!="exit"))throw new Problem("Публичный ключ выхода не совпадает.");
        if(x.Role=="panel" && (y.Role!="exit" || x.Peer==""))
            throw new Problem("Установленная панель пока не связана с выходом. Сопрягите узлы в разделе «Каскад» панели.");
    }
    void CheckTargets()
    {
        CheckPair(entry,exit);
        if(config.Mode!="resume")return;
        Host x=entry.State;
        if(x.Role!="panel" || x.Phase!="preparing" || x.Identity=="" || config.Ip!=entry.Ip || config.Parts.Count!=0)
            throw new Problem("Продолжить можно только сохранённую незавершённую установку панели. Проверьте узлы заново.");
        if(exit==null){
            if(config.ExitIp!="" || x.ExitIp!="" || x.Peer!="" || x.PublicKey!="" || x.Enabled)
                throw new Problem("Обнаружены данные каскада. Подключите тот же выход и проверьте сопряжение.");
        }
        else if(exit.State.Role!="exit" || exit.State.Identity=="" || config.ExitIp!=exit.Ip || x.ExitIp!=exit.Ip ||
                x.Port<1024 || x.Port>65535 || config.Port!=x.Port)
            throw new Problem("Не подтверждён исходный выход каскада. Изменения не внесены.");
    }
    // "resume" is a client-side entry-only operation. The pinned panel installer
    // resumes saved settings via its ordinary --update, not a fresh install.
    Config WireConfig=>config.Mode=="resume"?config with{Mode="update"}:config;
    sealed record WireRequest(string Op,string Task,string Peer,string Id,Host Expected,Config Config,bool ExitNode,
        string Revision,string Version,string Date,
        [property:JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingDefault)] bool ResumeEntryOnly);
    object Request(INode n,string op,string task,string peer="")=>new WireRequest(op,task,peer,Guid.NewGuid().ToString("N"),
        n.State,n==exit?WireConfig with{Domain="",Email="",Parts=[]}:WireConfig,n==exit,
        release.Revision,release.Version,release.Date,config.Mode=="resume" && n==exit && op=="validate");
    public async Task Validate(CancellationToken ct)
    {
        CheckTargets();
        if(config.Mode=="install" && entry.State.Role!="new")throw new Problem("Панель уже установлена.");
        async Task Preflight(INode n)
        {
            try{await n.Call<Job>(Request(n,"validate","validate"),ct);}
            catch(Problem e){throw new Problem(n.Ip+" — "+e.Message);}
        }
        await Task.WhenAll(exit==null?[Preflight(entry)]:new[]{Preflight(entry),Preflight(exit)});
    }

    public static async Task<string> Wait(INode n,Job job,Action<string> report,CancellationToken ct)
    {
        string id=job.Id, last="";
        while(job.Running)
        {
            if(last!=job.Message){last=job.Message;report(n.Ip+" · "+last);}
            await Task.Delay(1800,ct);
            job=await n.Call<Job>(new{op="status"},ct);
            if(job.Id!=id)throw new Problem("Изменился номер операции. Проверьте сервер заново.");
        }
        if(!string.IsNullOrEmpty(job.Error))throw new Problem(job.Error);
        return job.Message;
    }
    async Task<string> Run(INode n,string task,string label,CancellationToken ct,string peer="")
    {
        report(n.Ip+" · "+label);
        try{
            var job=await n.Call<Job>(Request(n,"start",task,peer),ct);
            string result=await Wait(n,job,report,ct);
            n.State=await n.Call<Host>(new{op="inspect"},ct);
            return result;
        }
        catch(Lost){throw new Lost(n.Ip+" · Связь прервалась. Этап мог продолжиться на VPS. Подключитесь повторно для проверки.");}
        catch(Problem e){throw new Problem(n.Ip+" · "+e.Message);}
    }
    public async Task<string> Execute(CancellationToken ct)
    {
        CheckTargets();
        // The confirmation screen may have been open for a long time. Recheck both
        // SSH sessions and the reviewed identities before the first write.
        report("Повторная проверка перед запуском");
        async Task Ready(INode n)
        {
            try{await n.Call<Job>(Request(n,"ready","ready"),ct);}
            catch(Problem e){throw new Problem(n.Ip+" · "+e.Message);}
        }
        await Task.WhenAll(exit==null?[Ready(entry)]:new[]{Ready(entry),Ready(exit)});
        if(config.Mode=="backup")return await Run(entry,"backup","Сохранение копии",ct);
        if(config.Mode=="health"){
            if(exit!=null)await Run(exit,"exitHealth","Проверка выхода",ct);
            return await Run(entry,"health","Проверка HTTPS и служб",ct);
        }
        if(config.Mode=="install" && exit!=null){
            if(entry.State.PublicKey=="")await Run(entry,"prepare","Подготовка входа",ct);
            if(exit.State.Role!="exit")await Run(exit,"exit","Установка выхода",ct,entry.State.PublicKey);
            CheckPair(entry,exit);
            await Run(entry,"pair","Проверка туннеля",ct,exit.State.PublicKey);
            CheckPair(entry,exit);
            if(entry.State.Peer=="")throw new Problem("Пара не подтверждена.");
        }
        if(config.Mode=="update" && exit!=null)await Run(exit,"monitor","Обновление мониторинга выхода",ct);
        if(config.Mode!="enable")await Run(entry,"panel","Настройка панели",ct);
        if(config.Mode=="resume"){
            if(entry.State.Role!="panel" || entry.State.Phase!="complete")
                throw new Problem("Панель не подтвердила завершение установки. Проверьте состояние входа.");
            return "Панель установлена. Состояние каскада не переключалось.";
        }
        if(exit!=null && (config.Mode is "install" or "enable" || entry.State.Enabled)){
            CheckPair(entry,exit);
            await Run(entry,"enable",entry.State.Enabled?"Проверка выхода":"Включение каскада",ct,exit.State.PublicKey);
        }
        return "Готово";
    }
}

