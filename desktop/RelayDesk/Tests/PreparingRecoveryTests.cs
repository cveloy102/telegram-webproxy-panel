using AutoTurnRelay;
using System.Collections.Concurrent;
using System.Text.Json;
using Xunit;

public class PreparingRecoveryTests
{
    const string A="192.0.2.1", B="192.0.2.2";
    static readonly Release release=new(new string('f',40),"1.0.0","2026-01-01T00:00:00Z");
    static Config Plan(string mode="resume")=>new(mode,"panel.example.org","",A,B,"test",51821,[]);
    sealed class Fake(string ip,Host host):INode
    {
        public string Ip=>ip;
        public Host State {get;set;}=host;
        public string Fail="";
        public bool StaysPreparing;
        public ConcurrentQueue<(string Op,string Task,string Mode,bool Resume)> Calls {get;}=new();
        public Task<T> Call<T>(object value,CancellationToken ct)
        {
            var j=JsonSerializer.SerializeToElement(value,JsonSerializerOptions.Web);
            string op=j.GetProperty("op").GetString()!;
            if(op=="inspect")return Task.FromResult((T)(object)State);
            var task=j.GetProperty("task").GetString()!;
            Calls.Enqueue((op,task,j.GetProperty("config").GetProperty("mode").GetString()!,(j.TryGetProperty("resumeEntryOnly",out var flag) && flag.GetBoolean())));
            if(op==Fail)throw new Problem("test fault");
            if(op=="start" && task=="panel" && !StaysPreparing)State=State with{Phase="complete"};
            return Task.FromResult((T)(object)new Job("local",task,false,"ok",""));
        }
        public string[] Writes=>Calls.Where(x=>x.Op=="start").Select(x=>x.Task).ToArray();
        public void Dispose(){}
    }
    static (Fake entry,Fake exit) Nodes(bool enabled=false)=>(
        new(A,new Host(Identity:"aa",Role:"panel",Domain:"panel.example.org",Ip:A,Phase:"preparing",ExitIp:B,
              Port:51821,PublicKey:"entry test key",Peer:"exit test key",Enabled:enabled,Components:[])),
        new(B,new Host(Identity:"bb",Role:"exit",Port:51821,PublicKey:"exit test key",Peer:"entry test key",Components:[])));
    [Theory,InlineData(false),InlineData(true)]
    public async Task ResumePreservesExitAndEnableState(bool enabled)
    {
        var (entry,exit)=Nodes(enabled); var priorExit=exit.State;
        var d=new Deployment(entry,exit,Plan(),release,_=>{});
        await d.Validate(default);await d.Execute(default);
        Assert.Equal(new[]{"validate","ready"},exit.Calls.Select(x=>x.Op).ToArray());
        Assert.Equal(new[]{"panel"},entry.Writes);Assert.Empty(exit.Writes);
        Assert.All(entry.Calls.Concat(exit.Calls),x=>Assert.Equal("update",x.Mode));
        Assert.All(entry.Calls,x=>Assert.False(x.Resume));Assert.True(exit.Calls.Single(x=>x.Op=="validate").Resume);
        Assert.False(exit.Calls.Single(x=>x.Op=="ready").Resume);
        Assert.Equal(priorExit,exit.State);Assert.Equal(enabled,entry.State.Enabled);
    }
    [Theory,InlineData("complete"),InlineData("https-pending"),InlineData("new"),InlineData("wrong-ip"),
     InlineData("wrong-peer"),InlineData("wrong-port"),InlineData("missing-exit-host"),InlineData("missing-identity")]
    public async Task ResumeRefusesUnconfirmedStateBeforeWrites(string fault)
    {
        var (entry,exit)=Nodes();
        entry.State=fault switch{
            "complete" or "https-pending"=>entry.State with{Phase=fault},
            "new"=>entry.State with{Role="new"},"wrong-ip"=>entry.State with{ExitIp="192.0.2.99"},
            "wrong-peer"=>entry.State with{Peer="wrong"},"wrong-port"=>entry.State with{Port=51822},
            "missing-exit-host"=>entry.State with{ExitIp=""},_=>entry.State with{Identity=""}};
        var d=new Deployment(entry,exit,Plan(),release,_=>{});
        await Assert.ThrowsAsync<Problem>(()=>d.Validate(default));await Assert.ThrowsAsync<Problem>(()=>d.Execute(default));
        Assert.Empty(entry.Calls);Assert.Empty(exit.Calls);
    }
    [Fact]public async Task ExitMustPassReadinessBeforeEntryChanges()
    {
        var (entry,exit)=Nodes();exit.Fail="ready";
        var d=new Deployment(entry,exit,Plan(),release,_=>{});
        await d.Validate(default);await Assert.ThrowsAsync<Problem>(()=>d.Execute(default));
        Assert.Empty(entry.Writes);Assert.Empty(exit.Writes);
    }
    [Fact]public async Task CannotReportSuccessWhileStillPreparing()
    {
        var (entry,exit)=Nodes();entry.StaysPreparing=true;
        var d=new Deployment(entry,exit,Plan(),release,_=>{});
        await Assert.ThrowsAsync<Problem>(()=>d.Execute(default));Assert.Empty(exit.Writes);
    }
    [Fact]public async Task SingleResumeRejectsPartialPairButAcceptsGenuineSingle()
    {
        var (entry,_)=Nodes();
        var d=new Deployment(entry,null,Plan() with{ExitIp="",Port=0},release,_=>{});
        await Assert.ThrowsAsync<Problem>(()=>d.Execute(default));Assert.Empty(entry.Calls);
        entry.State=entry.State with{ExitIp="",Peer="",PublicKey="",Port=0};
        await d.Validate(default);await d.Execute(default);Assert.Equal(new[]{"panel"},entry.Writes);
    }
    [Fact]public async Task ExplicitFullUpdateRetainsOriginalBehavior()
    {
        var (entry,exit)=Nodes(true);
        var d=new Deployment(entry,exit,Plan("update"),release,_=>{});
        await d.Validate(default);await d.Execute(default);
        Assert.Equal(new[]{"monitor"},exit.Writes);Assert.Equal(new[]{"panel","enable"},entry.Writes);
        Assert.All(exit.Calls,x=>Assert.False(x.Resume));
    }
}
