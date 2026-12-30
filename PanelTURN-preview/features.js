// Offline-only additions to the Terminal demo. No server API or real credentials.
const groups=['Личное','Семья','Друзья'], S={
 rules:{networks:3,minutes:5,traffic:4},hy:{port:24443,cover:0,url:'https://example.org',obfs:false},
 exitIP:'203.0.113.24',port:51820,paired:true,checked:true,auto:true,drive:true,folder:'Drive / PanelTURN',recipient:'age1-demo-01',
 feeds:['Личная','Работа'],feed:0,unlocked:true,version:'0.8.0',update:0,history:['0.8.0 · Успешно','0.7.0 · Успешно'],
 prevBase:'Вчера, 06:00',dismissed:false,confirm:null,failed:false,down:false
};
let seq=40;
const stamp=()=>new Date().toLocaleDateString('ru-RU'), dateAfter=n=>new Date(Date.now()+n*86400000).toLocaleDateString('ru-RU');
function enrich(u,p){
 u.group??=u.id%3;u.bound??=u.on?1:0;u.devices??=2;u.hash??='vk-demo-'+u.id;u.rev??=1;u.created??=dateAfter(-35-u.id);
}
lists.forEach((l,p)=>l.forEach(u=>enrich(u,p)));
const field=(key,label,val='',extra='')=>'<label>'+label+'<input autocomplete="off" name="'+key+'" value="'+esc(val)+'" required '+extra+'></label>',
 number=(key,label,val,min=0,max=10000)=>field(key,label,val,'type="number" min="'+min+'" max="'+max+'"'),
 select=(key,label,values,idx)=>'<label>'+label+'<select name="'+key+'">'+opts(values.map(esc),idx)+'</select></label>',
 check=(key,label,on=false,attr='')=>'<label class="same"><input type="checkbox" name="'+key+'" '+(on?'checked ':'')+attr+'> '+label+'</label>',
 hint=t=>'<p>'+t+'</p>', tiny=(a,t)=>btn(a,t,'tiny'),block=(title,body)=>'<section class="block"><h3>'+title+'</h3>'+body+'</section>',
 grid=(a,b)=>'<div class="layout"><div class="stack">'+a+'</div><div class="stack">'+b+'</div></div>',
 fold=(t,c)=>'<details><summary>'+t+'</summary>'+c+'</details>',
 formHTML=(id,fields,label='Сохранить')=>'<form data-demo="'+id+'" autocomplete="off">'+fields+'<div role="alert" class="red"></div><button class="primary">'+label+'</button></form>',
 dialogForm=(id,title,fields,label)=>pop(title,formHTML(id,fields,label)),
 demoSecret=field('demoPass','Пароль · учебное значение','PanelTURN-DEMO','readonly')+field('demoOtp','Код 2FA · учебное значение','123456','readonly'),
 download=(name,str)=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([str],{type:'text/plain'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)},
 qr=()=>'<div class="demoqr">/*QR*/</div>', txtCode=v=>'<code>'+esc(v)+'</code>';
function confirmDemo(title,msg,action){S.confirm=action;pop(title,hint(msg)+group(btn('confirmDemo','Подтвердить','primary'),btn('close','Отмена')))}
function openClient(id){part=0;query=filter='';selected=id;box.close();draw();if(innerWidth<=800)clientModal();else $('.detail').scrollIntoView({block:'nearest'})}
function toolsMenu(){
 pop('Управление','<div class="menu">'+[4,5,9,6,7,8].map(i=>btn('go:'+i,tools[i]+'<small>'+(i===9&&S.version==='0.8.0'?'●  ':'')+'→</small>')).join('')+btn('monitor','Мониторинг <small>→</small>')+iconSwitch()+btn('pack','Библиотека иконок <small>→</small>')+select('navIcons','Значки протоколов',['Цветные','Одноцветные','Без значков'],$('#nav').dataset.icons)+btn('logout','Выйти из демо →')+btn('reset','Сбросить демо','red')+'</div>')
}
function headerState(){
 $('#alertbar').innerHTML=move?'<div class="banner">Сервер остановлен для переноса '+tiny('go:6','Перейти →')+'</div>':S.down&&cascade?'<div class="banner">Обрыв туннеля · прямой выход заблокирован '+tiny('go:4','Каскад')+'</div>':S.update>0&&S.update<6?'<div class="banner">Обновление · '+stages[S.update]+' '+tiny('go:9','Подробнее')+'</div>':!S.dismissed&&page!==9&&S.version==='0.8.0'?'<div class="banner">'+btn('go:9','Доступна демоверсия 0.8.1 · Посмотреть →','flat tiny')+btn('dismiss','×','flat tiny')+'</div>':'';
}
function protocolSettings(){
 if(part===1){
 let active=page===0&&notice&&list().length;
 return block(page===3?'Журнал':'События',(active?'<div class="route">'+esc(list()[0].name)+' · Вход из трёх подсетей'+group(btn('inspect','Открыть ключ'),btn('ack','Проверил'))+'</div>':'')+journal()+list().slice(0,4).map((u,i)=>line('10:0'+(5-i),esc(u.name)+' · '+(live(u)?'Подключение':'Выдан профиль')+' '+tiny('inspect:'+u.id,'Открыть →'))).join(''))
 }
 if(page===0)return grid(block('Оповещения',formHTML('rules',number('networks','Порог одновременных подсетей',S.rules.networks,2,20)+number('minutes','Задержка предупреждения, мин',S.rules.minutes,1,60)+number('traffic','Уведомить о расходе за час, ГБ · 0 выключает',S.rules.traffic,0,10000)+hint('Только сообщение в журнале. Доступ остаётся открытым.'))),block('История',line('Трафик по дням','90 дней')+line('События','180 дней')+line('Автоблокировка','Выключена')+line('Telegram-бот','Не подключён')))
 if(page===1)return grid(block('Подключение и прикрытие',formHTML('hy',line('Домен / SNI','hy2.example.org')+line('TLS · Let’s Encrypt','Ещё 57 дней')+number('port','UDP-порт',S.hy.port,1,65535)+select('cover','Сайт прикрытия',['Своя страница','Другой HTTPS-сайт'],S.hy.cover)+'<div id="coverURL" '+(!S.hy.cover?'hidden':'')+'>'+field('url','Адрес HTTPS',S.hy.url,'type="url" '+(!S.hy.cover?'disabled':''))+'</div>'+check('obfs','Обфускация Salamander',S.hy.obfs)+hint('После смены порта или обфускации обновите ссылки пользователей.'),'Применить настройки')),block('Сервер',line('CPU',historyData.at(-1)[0][0]+'%')+line('RAM',historyData.at(-1)[0][1]+'%')+line('RAM Hysteria','122 МиБ')+group(btn('monitor','Мониторинг'))))
 return grid(block('Выход в интернет',line('Выход',cascade?esc(nodes[exit]):'Прямой RU')+(page===3?formHTML('split',select('mode','Общий маршрут qWDTT',routes,split)+hint('Применяется ко всем профилям. Соединения переподключатся.'),'Применить'):hint('Настройка маршрута доступна в каждом профиле. Адреса вне RU идут через каскад.'))+group(btn('go:4','Открыть каскад →'))),block('База российских IP',line('Сетей','12 987')+line('Обновлено',base)+line('Автообновление',S.rollback?'Приостановлено':'Ежедневно')+group(btn('geo','Обновить RU-базу'),btn('rollback','Вернуть предыдущую базу'))))
}
function journal(){return events.filter(e=>e.p===page).slice(0,15).map(e=>line(e.t,esc(e.s))).join('')+line('08:01','Служба запущена')}
function historyBars(u){
 let h=Array.from({length:14},(_,i)=>i===13?u.today:Math.max(0,u.used-u.today)/20*(1+.36*Math.sin(i+u.id))),max=Math.max(.01,...h);
 return '<div class="inset"><span class="cap">Трафик за 14 дней</span><div class="bars">'+h.map((n,i)=>'<button data-a="day:'+i+'" title="'+dateAfter(i-13)+' · '+gb(n)+'" style="--h:'+Math.max(2,n/max*100)+'%"></button>').join('')+'</div><small data-days>Сегодня · '+gb(u.today)+'</small></div>'
}
function extraDetail(u){
 let d=line('Создан',u.created)+line('Группа',groups[u.group]);
 if(page===3)d=line('Сервер','vk.example.org:56000')+line('Привязано устройств',u.bound+' из '+u.devices)+line('Подключено сейчас',live(u)?u.bound:0)+line('VK-хеши',esc(u.hash));
 if(page===0||page===1)d+=line('Последнее подключение',u.used?'Сегодня, 08:32':'—')+line('Последняя активность',live(u)?'Сейчас':u.used?'09:14':'—')+line(page?'Активных клиентов':'Секрет',page?(live(u)?1:0):'•••• DEMO-'+u.rev);
 if(page)d+=line('Действует до',u.days?dateAfter(u.days):'Без срока');
 let ips=u.used?Array.from({length:page?1:3},(_,i)=>fold('192.0.2.'+(u.id+i)+' · '+(live(u)&&!i?'Онлайн':'Офлайн'),line('Впервые',u.created)+line('Последнее',i?'Вчера':'Сегодня')+line('Подключений',i+5)+line('Трафик',gb(u.used/(page?1:3)))+line('Устройство',esc(u.device)))).join(''):hint('Ещё не подключался');
 return group(btn('link',page===2?'Конфиг / QR':'Ссылка / QR'),btn('pause',u.paused?'▷ Включить':'Ⅱ Пауза'),page===3?btn('extend','Продлить'):btn('rotate','Заменить ключ'),page===3?btn('unbind','Отвязать устройства'):page?btn('term','Срок доступа'):'',btn('remove','Удалить','red'))+d+(page<2?fold(page?'Клиенты':'Все IP',ips):'')+(page!==3?historyBars(u):'')
}
function clientFields(u,edit){
 if(page!==3)return select('group','Группа',groups,u.group||0);
 return field('hash','Ссылка на звонок VK или хеш · до 4 через запятую',u.hash||'vk-demo-'+seq,'maxlength="240"')+number('devices','Лимит устройств',u.devices||1,1,100)+hint('Используйте только тестовые ссылки. После изменения ссылки отправьте обновлённый профиль.')
}
function exportProfile(k=0){
 const u=user(),fmt=['AmneziaWG · .conf','AmneziaVPN · .vpn','RU-Beta для iOS · .conf'];
 S.format=k;S.share='demo://'+proto[page]+'/'+u.id+'/'+u.rev+(page===1?'?port='+S.hy.port+'&obfs='+S.hy.obfs:'')+(page===2?'/'+k:'');
 pop(esc(u.name),(page===2?select('format','Приложение',fmt,k):'')+(k===2?hint('RU-Beta использует исключения IPv4. Сервисы из списка увидят IP провайдера.'):qr()+hint('Учебный QR содержит DEMO. Реального подключения нет.'))+txtCode(S.share)+group(k!==2?btn('copy','Копировать'):'',page===2?btn('download','Скачать '+(k===1?'.vpn':'.conf')):''),proto[page]+' / Экспорт')
}
let monitorPart=0;
function monitor(view=monitorPart){
 const focused=box.open?document.activeElement?.dataset.a:null;monitorPart=view;
 const controls=(key,labels,active)=>labels.map((t,i)=>'<button type="button" class="'+(key==='load'&&active===i?'primary':'')+'" data-a="'+key+':'+i+'" aria-pressed="'+(active===i)+'">'+t+'</button>').join('');
 const panel='<section class="monitor-body"><div class="row route">'+btn('prev','‹','icon')+esc(nodes[node])+btn('next','›','icon')+'</div>'+
 '<div class="group views">'+controls('view',['Обзор','Сервер','Службы'],view)+'</div><div id="metrics"></div>'+
 (view===0?'<span class="cap">Нагрузка в демо</span><div class="group levels">'+controls('load',['Низкая','Обычная','Пиковая'],level)+'</div>':'')+
 '<div class="row" style="margin-top:12px"><small>Шаг 2 сек</small>'+btn('go:4','Каскад →','flat tiny')+'</div></section>';
 pop('',panel,'Нагрузка сервера');
 box.setAttribute('aria-label','Нагрузка сервера');if(focused)box.querySelector('[data-a="'+focused+'"]')?.focus({preventScroll:true});
 box.querySelector('[data-a="prev"]').setAttribute('aria-label','Предыдущий сервер');
 box.querySelector('[data-a="next"]').setAttribute('aria-label','Следующий сервер');
}
function monitorReadings(v){
 const link=line('Туннель',!cascade?'Выключен':S.down?'Обрыв':'<span class="ok">● 36 мс</span>');
 if(monitorPart===0)return '<span class="cap">Входящий трафик · 96 сек</span>'+graph(historyData.slice(-48).map(x=>x[node][3]))+line('Сеть · Мбит/с','↓ '+v[3]+' ↑ '+v[4])+line('CPU / RAM / Диск',v.slice(0,3).join('% · ')+'%')+line('Клиенты онлайн',lists.reduce((s,l,p)=>s+l.filter(u=>live(u,p)).length,0))+link;
 if(monitorPart===1)return '<span class="cap">Загрузка CPU · 1 час</span>'+graph(Array.from({length:60},(_,i)=>i===59?v[0]:Math.round(20+9*Math.sin(i*1.7)+7*Math.cos(i/3+node))))+line('Процессор','4 vCPU · '+v[0]+'%')+line('Память',fmt(v[1]*.08)+' / 8 ГиБ')+line('Диск',fmt(v[2]*.8)+' / 80 ГиБ')+line('Без перезагрузки','16 д 7 ч')+line('Каскад',cascade?esc(nodes[exit]):'Отключён')+link;
 const services=node?['Туннель','DNS-фильтр']:proto.concat(['Панель','СВАЛКА','BuferTURN']);
 const row=(name,cpu,ram)=>'<div class="services line"><span>'+name+'</span><span>'+cpu+'</span><span>'+ram+'</span></div>';
 return row('Служба','CPU','RAM')+services.map((t,i)=>((move&&i<4)||(!dns&&t==='DNS-фильтр')||(!cascade&&node))?row(t,'—','—'):row(t,fmt(v[0]/(i+3))+'%',''+(98+i*8)+' МиБ')).join('')
}
const stages=['Готово','Проверка подписи','Резервная копия','Установка','Перезапуск служб','Проверка HTTPS','Завершено'];
function manage(){
 const sections=[cascadeView,backupView,migrationView,syncView,buferView,updateView];
 root.innerHTML='<div class="row heading"><div><span class="cap">[ Управление / '+(page-3)+' ]</span><h1>'+tools[page-4]+'</h1></div>'+btn('menu','Все разделы ▾')+'</div>'+sections[page-4]()+fold('Журнал действий',journal())
}
function cascadeView(){
 let state=!S.paired?'Требуется ответ VPS':!S.checked?'Проверьте выход':move?'Перенос':cascade?(S.down?'Обрыв · трафик блокируется':'Включён · 36 мс'):'Прямой выход RU';
 return grid(block('Маршрут клиентов',line('Вход',nodes[0])+line('Выход',esc(nodes[exit]))+line('Туннель',state)+line('IPv4 / UDP',S.exitIP+' : '+S.port)+group(btn('testExit','Проверить выход'),btn('toggleExit',cascade?'Отключить каскад':'Включить каскад','primary'),btn('monitor','Мониторинг'))+group(tiny('exit','Сменить выход'),cascade?tiny('failure',S.down?'Восстановить связь':'Демо обрыва'):''))+
 block('Подключение выходного VPS',fold('1. Адрес сервера',formHTML('address',field('label','Название',nodes[exit],'maxlength="40"')+field('address','IPv4 · демо',S.exitIP)+number('port','UDP-порт',S.port,1,65535),'Сохранить адрес'))+
 fold('2. Данные RU и ответ установщика',hint('На выходном VPS нужен режим «Выходной узел каскада». Для макета использован тестовый ответ.')+txtCode('RU-DEMO · UDP '+S.port)+group(tiny('copyRu','Скопировать данные RU'))+formHTML('pair',field('reply','Ответ установщика','{"node":"DEMO-EXIT"}'),'Добавить ответ'))+fold('3. Проверка',hint('Сверьте выходной IP с адресом VPS и включите каскад. При обрыве прямой выход заблокирован.')+group(btn('testExit','Проверить выход')))),
 block('Блокировка рекламы',line('DNS-фильтр',!cascade||S.down||move?'Нет связи с выходом':dns?'Активен':'Выключен')+line('Провайдер','AdGuard DNS')+hint('Общий фильтр для обычного DNS через выход. Прямые подключения и собственный DoH приложений не затрагиваются.')+group(btn('toggleDNS',dns?'Выключить фильтр':'Включить фильтр'))+fold('Как подключить модуль',hint('На выходном узле используется режим --exit-dns. В демо модуль уже подключён.'))))
}
function snapshot(label){copies.unshift({label,data:structuredClone(lists)});copies.length=Math.min(5,copies.length)}
function backupView(){
 return grid(block('Google Диск',line('Диск',S.drive?'Подключён':'Нет подключения')+line('Последняя копия',esc(copies[0].label||copies[0]))+line('Автоматические копии',move?'Приостановлены':S.auto?'Включены':'Выключены')+group(btn('saveCopy','Создать копию','primary'),btn('connectDrive','Переподключить Диск'))+
 fold('Настройки копирования',formHTML('drive',field('folder','Папка на Диске',S.folder)+field('recipient','Публичная часть · только демо',S.recipient)+group(tiny('newKey','Создать и скачать ключ'))+check('auto','После изменений и раз в сутки',S.auto),'Сохранить настройки'))+
 fold('Что сохраняется',hint('Ключи, история, настройки сервисов и данные панели. Макет хранит только снимок демо-клиентов до закрытия страницы.'))+
 fold('Как восстановить на другом VPS',hint('Для восстановления нужны архив и отдельный ключ. При переносе сохраняются домены и порты.')+group(btn('go:6','Перенос сервера →')))),
 block('Последние копии',copies.map((c,i)=>line(esc(c.label||c),tiny('restore:'+i,c.data?'Восстановить':'Проверить'))).join('')+hint('В макете копии остаются в памяти вкладки. Google Диск не используется.')))
}
function migrationView(){return grid(block('Перенос сервера',line('Состояние',move?'Остановлен':'Работает')+line('Службы','Telegram · Hysteria · AWG · qWDTT')+line('Копия',esc(copies[0].label||copies[0]))+hint('Для подтверждения введите panel.example.org. Действие затрагивает только демо.')+formHTML('migrate',field('domain','Домен','panel.example.org'),move?'Возобновить работу':'Остановить и создать финальную копию')+(move?group(btn('saveCopy','Повторить загрузку')):'')),
 block('Порядок переноса',hint('1. Проверьте копию на Диске и доступность ключа восстановления.')+hint('2. Остановите подключения, затем восстановите архив на новом VPS в режиме ожидания.')+hint('3. Переключите DNS. Перед возобновлением работы проверьте, что второй сервер остановлен.')+group(btn('go:5','Резервные копии →'))))}
function syncView(){return grid(block('Сервер синхронизации',line('Статус','● Работает')+line('Адрес','sync.example.org')+line('Регистрация из приложений',registration?'Открыта':'Закрыта')+group(btn('register',registration?'Закрыть регистрацию':'Открыть регистрацию'),btn('account','+ Новый аккаунт','primary'))+fold('Копирование и перенос',hint('Аккаунты и записи переносятся вместе с панелью. Приложения синхронизируются при следующем подключении.'))),
 block('Аккаунты · '+accounts.length,accounts.map((a,i)=>'<div class="route">'+esc(a)+group(tiny('password:'+i,'Сменить пароль'),tiny('drop:'+i,'Удалить'))+'</div>').join('')||hint('Аккаунтов нет')))}
function buferView(){
 return grid(block('Общий буфер обмена',line('Служба','● Доступна')+line('Адрес','buffer.example.org')+line('Проверено',time())+group(tiny('refreshFeeds','Обновить список'),tiny('clearCodes','Очистить коды в этой вкладке'))+
 select('feed','Лента',S.feeds,S.feed)+line('Ключ ленты',S.unlocked?'В памяти демо':'Не загружен')+group(btn('invite','Выдать приглашение','primary'),btn('prepare','+ Создать ленту'))+
 fold('Ключи и приватность',hint('Коды здесь учебные. Очистка убирает их из представления, но не отзывает приглашения. Не вставляйте настоящие ключи.'))),
 block('Приглашения',hint('Каждый код действует 24 часа для одного устройства.')+invites.map((v,i)=>v.feed===S.feed?'<div class="route">'+esc(v.name)+' · '+v.date+(v.visible?txtCode(v.code):'')+group(v.code?tiny('reveal:'+i,v.visible?'Скрыть код':'Показать код'):'',tiny('revoke:'+i,'Отозвать'))+'</div>':'').join('')+(!invites.some(v=>v.feed===S.feed)?hint('Для этой ленты приглашений нет.'):'')+(S.retry?group(btn('retry','Повторить выдачу')):'')))
}
function updateView(){
 let running=S.update>0&&S.update<6;
 return grid(block('Стабильный канал',line('Установлено',S.version)+line('Последняя проверка',S.checkedAt||'Сегодня, 08:00')+line('Следующая проверка','Через 12 часов')+
 (running?'<div class="inset">'+stages[S.update]+'<div class="track"><i class="good" style="width:'+S.update*16+'%"></i></div></div>':S.version==='0.8.0'?'<div class="route"><h2>0.8.1 · демо</h2>'+hint('Пример релиза. Исправления отображения статистики и журнала.')+group(btn('install','Обновить','primary'),btn('release','Описание релиза ↗'))+'</div>':hint('Установлена последняя демоверсия.'))+
 (!running?group(btn('checkRelease','Проверить обновления')):'')),block('История обновлений',S.history.slice(0,10).map((h,i)=>fold(h,hint(i?'Завершено. Службы доступны.':S.failed?'Предыдущая версия восстановлена.':'Проверка пакета, копирование и запуск служб завершены.'))).join('')+hint('Здесь показана имитация установки. Никакие файлы сервера не меняются.')))
}
function runUpgrade(fail){
 S.update=1;S.failed=false;finish('Запущена демонстрация обновления');
 const interval=setInterval(()=>{
  S.update++;if(S.update===2)snapshot('Перед обновлением · '+time());
  if(S.update===6){clearInterval(interval);S.failed=fail;if(!fail)S.version='0.8.1';S.history.unshift('0.8.1 · '+(fail?'Ошибка · откат':'Успешно')+' · '+time());events.unshift({p:9,t:time(),s:fail?'Откат к 0.8.0':'Установка завершена'})}
  headerState();if(page===9)manage()
 },1100)
}
function auth(step=0){
 let content=[formHTML('login',demoSecret+hint('Можно использовать резервный код.')+group(tiny('reserve','Подставить резервный код'),tiny('setup','Первый запуск')),'Войти →'),
 formHTML('owner',field('owner','Код владельца','DEMO-OWNER','readonly')+field('pass','Новый пароль · пример','PanelTURN-DEMO','readonly'),'Продолжить →'),
 formHTML('factor',qr()+txtCode('DEMO-SECRET')+field('otp','Код из приложения','123456','readonly'),'Подтвердить и войти'),
 txtCode('DEMO-4521 · DEMO-3348 · DEMO-2744')+group(btn('loginDemo','Сохранил, открыть панель →','primary'))];
 pop(['Вход в панель','Первый запуск','Второй фактор','Резервные коды'][step],hint('Учебный режим. Реальные пароли и коды не нужны.')+content[step])
}

function feedDialog(creating,offline=0,draft=false){
 const choice=select(creating?'createMode':'issueMode',creating?'Где создать ключ':'У кого ключ',creating?['На этом устройстве','Ключ создан офлайн']:['Ключ у меня','Есть только отпечатки'],offline);
 let fields=creating?field('title','Название',S.draft||'Новая лента','maxlength="32"'):line('Лента',esc(S.feeds[S.feed]));
 fields+=choice;
 if(offline)fields+=field('fingerprint','Отпечаток ленты','DEMO-FEED','readonly')+(creating?'':field('token','Отпечаток приглашения','DEMO-TOKEN','readonly'));
 else if(creating&&draft)fields+=group(tiny('recovery','Показать код восстановления'),tiny('cancelDraft','Отменить подготовку'))+'<div id="recovery" hidden>'+txtCode('DEMO-RECOVERY-'+seq)+'</div>'+check('saved','Я сохранил код восстановления',false,'required');
 else if(!creating)fields+=S.unlocked?group(tiny('forget','Забыть ключ')):group(tiny('paste','Вставить ключ ленты'),tiny('manual','Вставить вручную'));
 if(!creating)fields+=check('failure','Смоделировать сбой выдачи');
 dialogForm(creating?(draft||offline?'newFeed':'draft'):'issue',creating?'Отдельная лента':'Приглашение',fields,creating?(draft||offline?'Создать ленту':'Подготовить ключ'):'Выдать приглашение')
}
function issue(feed,offline){
 let id=++seq;invites.unshift({feed,name:'Приглашение №'+id,code:offline?'':'DEMO-INVITE-'+id,visible:false,date:'до '+dateAfter(1)+' '+time()});S.retry=null;S.feed=feed;finish('Приглашение выдано')
}
function interactions(a,arg,i,b,u){
 switch(a){
 case 'nodeNext':case 'nodePrev':node=(node+(a==='nodeNext'?1:2))%3;meter();break;
 case 'showDevices':toggleDevices();break;
 case 'menu':toolsMenu();break;
 case 'logout':auth();break;
 case 'setup':auth(1);break;
 case 'loginDemo':finish('Вход выполнен');break;
 case 'reserve':box.querySelector('[name=demoOtp]').value='DEMO-4521';break;
 case 'dismiss':S.dismissed=true;headerState();break;
 case 'confirmDemo':S.confirm?.();break;
 case 'day':b.parentElement.nextElementSibling.textContent=b.title;break;
 case 'ack':notice=false;finish('Событие проверено');break;
 case 'inspect':openClient(i||list()[0].id);break;
 case 'term':dialogForm('term','Срок доступа','<label>Последний день доступа · UTC+6<input type="date" name="expires" min="'+isoDay(0)+'" value="'+(u.days?isoDay(u.days):'')+'"></label>'+check('enforce','Отключить после окончания срока',u.enforce)+hint('Пустая дата означает бессрочный доступ. Без автоматического отключения появится только предупреждение.'));break;
 case 'extend':dialogForm('extend','Продлить профиль',line('Осталось',expiry(u))+(u.days>=365?hint('Уже задан максимальный срок.'):number('days','Добавить дней',Math.min(30,365-u.days),1,365-u.days)),'Продлить');break;
 case 'rotate':confirmDemo('Заменить ключ?','Старая ссылка перестанет действовать.',()=>{u.rev++;u.on=false;finish('Ключ заменён');exportProfile()});break;
 case 'unbind':confirmDemo('Отвязать все устройства?','Подключения будут закрыты.',()=>{u.bound=0;u.on=false;finish('Устройства отвязаны')});break;
 case 'link':exportProfile();break;
 case 'copy':case 'copyRu':navigator.clipboard?.writeText(a==='copy'?S.share:'RU-DEMO · UDP '+S.port).then(()=>b.textContent='Скопировано').catch(()=>b.textContent='Выделите текст вручную');break;
 case 'download':download('DEMO-'+u.id+(S.format===2?'-RU-Beta':'')+(S.format===1?'.vpn':'.conf'),'# Учебный профиль, без доступа\n# '+S.share);break;
 case 'geo':S.prevBase=base;base=time();S.rollback=false;finish('База обновлена');break;
 case 'rollback':confirmDemo('Вернуть предыдущую базу?','Автообновление приостановится до ручной проверки.',()=>{base=S.prevBase;S.rollback=true;finish('Возвращена предыдущая база')});break;
 case 'exit':exit=3-exit;S.exitIP=exit===1?'203.0.113.24':'198.51.100.55';S.paired=S.checked=true;S.down=false;finish('Выход изменён');break;
 case 'testExit':if(!S.paired||S.down){log('Сначала восстановите связь и добавьте ответ VPS');break}S.checked=true;finish('Проверка пройдена · '+S.exitIP);break;
 case 'toggleExit':if(!cascade&&!S.checked){log('Проверьте выход перед включением');break}confirmDemo(cascade?'Выключить каскад?':'Включить каскад?',cascade?'Клиентам будет разрешён прямой выход через RU.':'Подключения будут установлены заново.',()=>{S.down=false;cascade=!cascade;finish(cascade?'Каскад включён':'Прямой выход RU')});break;
 case 'failure':S.down=!S.down;finish(S.down?'Туннель недоступен':'Связь восстановлена');break;
 case 'toggleDNS':if(!cascade||S.down||move){log('Сначала включите каскад и проверьте связь');break}confirmDemo('Изменить DNS-фильтр?','Правило общее для выходного узла.',()=>{dns=!dns;finish(dns?'Фильтр включён':'Фильтр выключен')});break;
 case 'saveCopy':snapshot('Сегодня · '+time());finish('Копия сохранена в демо');break;
 case 'newKey':confirmDemo('Создать ключ восстановления?','Учебный файл не содержит рабочего ключа.',()=>{let x='age1-demo-'+(++seq);document.querySelector('[name=recipient]').value=x;download('PanelTURN-DEMO.txt','DEMO ONLY '+x);box.close()});break;
 case 'connectDrive':dialogForm('connect','Подключение Google Диска',hint('В панели используется авторизация rclone. Здесь вместо токена подготовлен тестовый пример. Не вставляйте секреты.')+field('token','JSON-токен rclone','{"demo":true}','readonly'),'Подключить Диск');break;
 case 'account':case 'password':dialogForm(a,a==='account'?'Новый аккаунт':'Смена пароля',(a==='account'?field('email','Демо-логин','user'+(++seq)+'@example.org','type="email"'):line('Аккаунт',esc(accounts[i])))+field('pass','Учебный пароль · от 8 символов','DEMO-'+(++seq)+'-only','readonly'));break;
 case 'refreshFeeds':finish('Список обновлён');break;
 case 'prepare':S.draft='';feedDialog(true);break;
 case 'invite':feedDialog(false);break;
 case 'forget':S.unlocked=false;feedDialog(false);break;
 case 'paste':S.unlocked=true;feedDialog(false);break;
 case 'manual':dialogForm('manual','Ключ ленты',field('key','Только демо-код','DEMO-FEED','pattern="DEMO-.+"'),'Подставить');break;
 case 'recovery':$('#recovery').hidden=!$('#recovery').hidden;b.textContent=$('#recovery').hidden?'Показать код восстановления':'Скрыть код';break;
 case 'cancelDraft':S.draft='';feedDialog(true);break;
 case 'reveal':invites[i].visible=!invites[i].visible;manage();break;
 case 'clearCodes':S.unlocked=false;S.retry=null;invites.forEach(v=>{v.visible=false;v.code=''});finish('Коды очищены');break;
 case 'retry':issue(S.retry.feed,S.retry.offline);break;
 case 'checkRelease':S.checkedAt=time();finish('Проверка завершена');break;
 case 'release':pop('Демо-релиз 0.8.1',hint('Тестовый выпуск для просмотра установки. Публичный репозиторий панели открывается по ссылке.')+'<a href="https://github.com/cveloy102/telegram-webproxy-panel/releases" target="_blank" rel="noopener noreferrer">Релизы на GitHub ↗</a>');break;
 case 'install':dialogForm('upgrade','Обновить до 0.8.1?',hint('Учебная установка с резервной копией. Можно перейти в другие разделы и вернуться.')+demoSecret+check('fail','Показать ошибку и откат'),'Начать обновление');break;
 default:return false;
 }
 return true
}
function demoSubmit(f,d){
 const u=user(),err=t=>f.querySelector('[role=alert]').textContent=t;
 switch(f.dataset.demo){
 case 'rules':S.rules=d;finish('Настройки оповещений сохранены');break;
 case 'hy':if(+d.cover&&!d.url.startsWith('https://'))return err('Укажите HTTPS-адрес');confirmDemo('Применить настройки?','Клиенты Hysteria переподключатся.',()=>{S.hy={port:+d.port,cover:+d.cover,url:d.url||S.hy.url,obfs:!!d.obfs};finish('Настройки применены')});break;
 case 'split':split=+d.mode;finish('Общий маршрут изменён');break;
 case 'term':u.days=d.expires?Math.max(1,Math.round((Date.parse(d.expires)-Date.parse(isoDay(0)))/86400000)):0;u.enforce=!!d.enforce;finish('Срок изменён');break;
 case 'extend':u.days+=Number(d.days||0);finish('Срок обновлён');break;
 case 'address':if(!validIP(d.address))return err('Нужен корректный IPv4');nodes[exit]=d.label;S.exitIP=d.address;S.port=+d.port;S.paired=S.checked=cascade=S.down=false;finish('Добавьте ответ выходного VPS');break;
 case 'pair':try{if(!JSON.parse(d.reply)?.node)throw Error()}catch{return err('Используйте тестовый JSON с полем node')};S.paired=true;S.checked=false;cascade=false;S.down=false;finish('Ответ принят. Проверьте выход');break;
 case 'drive':S.folder=d.folder;S.recipient=d.recipient;S.auto=!!d.auto;finish('Настройки копирования сохранены');break;
 case 'connect':S.drive=true;finish('Тестовый Диск подключён');break;
 case 'migrate':if(d.domain!=='panel.example.org')return err('Домен не совпадает');confirmDemo(move?'Возобновить работу?':'Остановить все подключения?',move?'Проверьте DNS и состояние второго сервера.':'Будет создана финальная демо-копия.',()=>{move=!move;if(move)snapshot('Финальная · '+time());finish(move?'Перенос подготовлен':'Службы запущены')});break;
 case 'account':if(accounts.includes(d.email))return err('Логин занят');accounts.push(d.email);finish('Аккаунт создан');break;
 case 'password':finish('Пароль изменён в демо');break;
 case 'manual':S.unlocked=true;feedDialog(false);break;
 case 'draft':S.draft=d.title;feedDialog(true,0,true);break;
 case 'newFeed':if(!d.title.trim()||S.feeds.includes(d.title.trim()))return err('Задайте уникальное имя');S.feeds.push(d.title.trim());S.feed=S.feeds.length-1;S.unlocked=!+d.createMode;seq++;finish('Лента создана');break;
 case 'issue':if(!+d.issueMode&&!S.unlocked)return err('Подставьте учебный ключ');if(d.failure){S.retry={feed:S.feed,offline:+d.issueMode};finish('Сбой выдачи. Нажмите «Повторить выдачу»')}else issue(S.feed,+d.issueMode);break;
 case 'upgrade':runUpgrade(!!d.fail);break;
 case 'login':finish('Вход выполнен');break;
 case 'owner':auth(2);break;
 case 'factor':auth(3);break;
 case 'ip':if(!validIP(d.ip))return err('Укажите IPv4');$('#result').innerHTML=line(d.ip,esc(nodes[cascade&&(u.route||!d.ip.startsWith('192.0.2.'))?exit:0]));break;
 }
}
const isoDay=n=>new Date(Date.now()+21600000+n*86400000).toISOString().slice(0,10);
function flowChart(u,last){
 let ds=historyData.map(x=>x.speeds[page][u.id]||0),us=historyData.map(x=>x.uploads[page][u.id]||0),max=Math.max(...ds,...us,1);
 let curve=(a,col)=>'<polyline points="'+a.map((v,i)=>i*300/(a.length-1)+','+(77-v*73/max)).join(' ')+'" fill="none" stroke="'+col+'" stroke-width="1.45" vector-effect="non-scaling-stroke"/>';
 let bar=(label,values,cap,color)=>{let pct=Math.min(100,Math.round(values.at(-1)*100/(cap||1)));return '<div><small style="color:'+color+'">'+label+(cap?' · '+pct+'%':'')+'</small>'+(cap?'<span class="track"><i style="width:'+pct+'%;background:'+color+'"></i></span>':'')+'</div>'};
 return '<div class="flowlimits">'+bar('↓ Скачивание',ds,page===2&&u.speed,'var(--online)')+bar('↑ Отдача',us,page===2&&u.send,'var(--upload)')+'</div><svg class="graph" viewBox="0 0 300 80" preserveAspectRatio="none"><path d="M0 16H300 M0 46H300 M0 77H300" stroke="var(--divider)" fill="none"/>'+curve(ds,'var(--online)')+curve(us,'var(--upload)')+'</svg>'
}
function validIP(ip){return ip.split('.').length===4&&ip.split('.').every(n=>/^\d{1,3}$/.test(n)&&+n<256)}
document.addEventListener('change',e=>{
 let x=e.target;
 if(x.name==='navIcons'){$('#nav').dataset.icons=x.value;box.close()}
 if(x.name==='format')exportProfile(+x.value);
 if(x.name==='feed'){S.feed=+x.value;S.unlocked=false;manage()}
 if(x.name==='issueMode')feedDialog(false,+x.value);
 if(x.name==='createMode'){S.draft=x.form.elements.title.value;feedDialog(true,+x.value)}
 if(x.name==='cover'){$('#coverURL').hidden=!+x.value;$('#coverURL input').disabled=!+x.value}
})
