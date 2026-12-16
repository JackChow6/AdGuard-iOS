package cn.stockassistant.pro;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.widget.*;
import android.view.View;
import org.json.*;
import java.net.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.*;

public final class LeaderWatchActivity extends Activity {
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final Handler ui=new Handler(Looper.getMainLooper());
    private EditText key,date,prior;
    private TextView output,status;
    private Button refresh,auctionButton,depthButton,monitorButton;
    private final DepthMonitor monitor=new DepthMonitor();
    private String monitorStock="",monitorDay="",monitorToken="";
    private boolean monitoring=false;
    private int monitorGeneration=0,monitorErrors=0;
    private final Runnable monitorTick=()->pollDepth();
    private CheckBox auto;
    private boolean foreground=false, busy=false;
    private final Runnable tick=new Runnable(){public void run(){if(foreground&&!destroyed&&auto.isChecked()){if(!busy&&today().equals(date.getText().toString().trim())&&inMarketWindow())load();else if(!busy)status.setText("自动刷新暂停：仅当日、工作日交易时段；不含节假日识别");ui.postDelayed(this,60000);}}};
    private static String today(){SimpleDateFormat f=new SimpleDateFormat("yyyyMMdd",Locale.US);f.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));return f.format(new Date());}
    private static boolean inMarketWindow(){Calendar c=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));int day=c.get(Calendar.DAY_OF_WEEK),m=c.get(Calendar.HOUR_OF_DAY)*60+c.get(Calendar.MINUTE);return day>=Calendar.MONDAY&&day<=Calendar.FRIDAY&&((m>=565&&m<=690)||(m>=780&&m<=905));}
    private static String requestClock(){SimpleDateFormat f=new SimpleDateFormat("yyyy-MM-dd HH:mm:ss",Locale.US);f.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));return f.format(new Date())+" 北京时间";}
    private volatile boolean destroyed=false;
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root=new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int p=(int)(16*getResources().getDisplayMetrics().density);
        root.setPadding(p,p,p,p);
        TextView title=new TextView(this);title.setText("龙头观察 V1.2.1");title.setTextSize(24);root.addView(title);
        TextView disclaimer=new TextView(this);
        disclaimer.setText("只读研究工具 · 非交易信号\n历史涨停池为收盘数据；当日盘中快照可能变化。");
        root.addView(disclaimer);
        key=new EditText(this);key.setHint("KLineAPI 密钥（本次使用）");
        key.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setSaveEnabled(false);String supplied=getIntent().getStringExtra("session_key");if(supplied!=null){key.setText(supplied);getIntent().removeExtra("session_key");}root.addView(key);
        date=new EditText(this);date.setHint("交易日期 YYYYMMDD");date.setSingleLine(true);
        date.setInputType(InputType.TYPE_CLASS_NUMBER);
        SimpleDateFormat fmt=new SimpleDateFormat("yyyyMMdd",Locale.US);
        fmt.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));date.setText(fmt.format(new Date()));root.addView(date);
        refresh=new Button(this);refresh.setText("查询涨停池 / 连板天梯");root.addView(refresh);
        prior=new EditText(this);prior.setHint("上一交易日 YYYYMMDD（竞价观察用）");prior.setSingleLine(true);prior.setInputType(InputType.TYPE_CLASS_NUMBER);root.addView(prior);
        auctionButton=new Button(this);auctionButton.setText("竞价观察（最多15只首板）");root.addView(auctionButton);
        auctionButton.setOnClickListener(v->loadAuction());
        depthButton=new Button(this);depthButton.setText("个股五档 / 逐笔成交");root.addView(depthButton);
        depthButton.setOnClickListener(v->depthDialog());
        monitorButton=new Button(this);monitorButton.setText("连续五档观察");root.addView(monitorButton);
        monitorButton.setOnClickListener(v->{if(monitoring)stopMonitor("已停止连续观察");else monitorDialog();});
        auto=new CheckBox(this);auto.setText("交易时段每60秒刷新（仅前台）");auto.setSaveEnabled(false);root.addView(auto);
        status=new TextView(this);root.addView(status);
        auto.setOnCheckedChangeListener((button,checked)->{ui.removeCallbacks(tick);if(checked&&foreground&&!monitoring)ui.post(tick);});
        ScrollView scroll=new ScrollView(this);output=new TextView(this);
        output.setTextSize(15);output.setTextIsSelectable(true);scroll.addView(output);
        root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(root);
        refresh.setOnClickListener(v->load());
    }
    private void load() {
        if(busy||monitoring||destroyed||!foreground)return;
        final String token=key.getText().toString().trim(), day=date.getText().toString().trim();
        if(token.isEmpty()||!validDate(day)){status.setText("请输入密钥及有效日期");return;}
        busy=true;refresh.setEnabled(false);auctionButton.setEnabled(false);depthButton.setEnabled(false);output.setText("");status.setText("查询中…");
        worker.execute(()->{
            String result;
            try{
                JSONObject pool=request("limit_up",day,token);
                JSONObject ladder=request("lianban",day,token);
                result=render(pool,ladder,day);
            }catch(Exception ex){result="查询失败："+(ex instanceof IOException?ex.getMessage():"响应格式或日期校验失败");}
            final String msg=result, received=requestClock();
            ui.post(()->{if(!destroyed){busy=false;refresh.setEnabled(true);auctionButton.setEnabled(true);depthButton.setEnabled(true);if(foreground&&day.equals(date.getText().toString().trim())&&token.equals(key.getText().toString().trim())){output.setText(msg);status.setText("请求结束："+received+"；非行情更新时间");}else{output.setText("");status.setText("查询条件或页面状态已改变，请重新刷新");}}});
        });
    }
    private void loadAuction(){
        if(busy||monitoring||destroyed||!foreground)return;
        final String token=key.getText().toString().trim(),day=date.getText().toString().trim(),prev=prior.getText().toString().trim();
        if(token.isEmpty()||!validDate(day)||!validDate(prev)||prev.compareTo(day)>=0||day.compareTo(today())>0){status.setText("请输入有效日期和密钥；上一交易日必须早于查询日");return;}
        if(day.equals(today())){
            Calendar t=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));
            if(t.get(Calendar.HOUR_OF_DAY)*60+t.get(Calendar.MINUTE)<565){status.setText("北京时间09:25之前不查询当日竞价");return;}
        }
        auto.setChecked(false);busy=true;refresh.setEnabled(false);auctionButton.setEnabled(false);depthButton.setEnabled(false);
        status.setText("竞价观察查询中（自动刷新已暂停）");output.setText("");
        worker.execute(()->{
            String msg;
            try{msg=auctionReport(token,prev,day);}
            catch(Exception ex){msg="竞价查询失败："+(ex instanceof IOException?ex.getMessage():"响应校验失败");}
            final String result=msg,received=requestClock();
            ui.post(()->{if(!destroyed){busy=false;refresh.setEnabled(true);auctionButton.setEnabled(true);depthButton.setEnabled(true);
                if(foreground&&day.equals(date.getText().toString().trim())&&prev.equals(prior.getText().toString().trim())&&token.equals(key.getText().toString().trim())){output.setText(result);status.setText("请求结束："+received+"；非行情更新时间");}
                else{output.setText("");status.setText("查询条件已改变，请重新查询");}
            }});
        });
    }
    static double number(JSONObject r,String k)throws JSONException{
        Object x=r.opt(k);
        if(!(x instanceof Number)||!Double.isFinite(((Number)x).doubleValue()))throw new JSONException("invalid numeric");
        return ((Number)x).doubleValue();
    }
    static String auctionBand(double gap){return gap<0?"低开":gap<=3?"0%～3%":gap<=6?"3%～6%":"6%以上";}
    private String auctionReport(String token,String prev,String day)throws Exception{
        JSONArray pool=validated(request("limit_up",prev,token),prev);
        ArrayList<JSONObject> candidates=new ArrayList<>();
        Map<String,Integer> industries=new HashMap<>();
        for(int i=0;i<pool.length();i++){String k=field(pool.getJSONObject(i),"industry");if(!"缺失".equals(k))industries.put(k,industries.getOrDefault(k,0)+1);}
        for(int i=0;i<pool.length();i++){
            JSONObject r=pool.getJSONObject(i);String c=r.optString("code"),n=r.optString("name");
            // Prefix and name are preliminary checks, not authoritative ST or listing status.
            if((c.startsWith("60")||c.startsWith("00"))&&r.optInt("lianban",-1)==1&&!n.toUpperCase(Locale.ROOT).contains("ST"))candidates.add(r);
        }
        candidates.sort(Comparator.comparing(r->r.optString("code")));
        ArrayList<String[]> rows=new ArrayList<>();int attempts=0,invalid=0;
        String stop="";
        for(JSONObject r:candidates.subList(0,Math.min(15,candidates.size()))){
            if(destroyed||Thread.currentThread().isInterrupted()){stop="页面关闭";break;}
            String c=r.optString("code");attempts++;
            try{
                JSONArray a=validated(request("auction_history",day,token,c),day);
                if(a.length()!=1)throw new JSONException("count");
                JSONObject v=a.getJSONObject(0);
                if(!c.equals(v.optString("code"))||!day.equals(v.optString("date").replace("-","")))throw new JSONException("identity");
                double open=number(v,"open"),amount=number(v,"amount"),vol=number(v,"vol"),gap=number(v,"change_pct"),pc=number(r,"price");
                if(open<=0||amount<=0||vol<=0||pc<=0||Math.abs(gap-(open/pc-1)*100)>.15)throw new JSONException("numeric mismatch");
                String industry=field(r,"industry");
                int peers=industries.containsKey(industry)?industries.get(industry)-1:-1;
                Object b=r.opt("zbc");double breaks=b instanceof Number?((Number)b).doubleValue():Double.NaN;
                LeaderResearch.Result score=LeaderResearch.assess(gap,r.optString("fbt",null),breaks,peers);
                String tag=(score.cohort?"下午封板＋低溢价研究组":"普通观察")+"；条件匹配 "+score.matched+"/2；信息覆盖 "+score.available+"/"+score.total+"\n"+score.explanation;
                rows.add(new String[]{Double.toString(gap),c+" "+field(r,"name")+"  "+String.format(Locale.US,"%+.2f%%",gap)+"  "+auctionBand(gap)+"\n竞价价 "+open+"  成交额原值 "+amount+"\n首次封板 "+field(r,"fbt")+"  炸板 "+field(r,"zbc")+"\n"+tag+"（非买入信号）\n"});
            }catch(IOException ex){invalid++;if("HTTP 401".equals(ex.getMessage())||"HTTP 403".equals(ex.getMessage())||"HTTP 429".equals(ex.getMessage())){stop="授权或频率限制，已停止";break;}}
            catch(Exception ex){invalid++;}
            if(attempts<Math.min(15,candidates.size()))Thread.sleep(1100);
        }
        rows.sort((a,b)->Double.compare(Double.parseDouble(b[0]),Double.parseDouble(a[0])));
        StringBuilder s=new StringBuilder("竞价观察 "+day+"\n参考涨停日 "+prev+"（相邻交易日由用户确认）\n主板代码/名称初筛 "+candidates.size()+"只；按代码抽取前15只，非全市场排行榜\n请求 "+attempts+"；有效 "+rows.size()+"；失败 "+invalid+"\n");
        if(!stop.isEmpty())s.append(stop).append("\n");
        s.append("竞价发布时间和实际成交能力未验证；除权等差异可能导致数据剔除。\n条件匹配仅表示两个研究条件的符合数，不是胜率。行业与炸板仅描述；盘中承接尚无数据。\n研究分组没有买卖权限。\n\n");
        for(String[] x:rows)s.append(x[1]).append("\n");
        if(rows.isEmpty())s.append("暂无可校验竞价记录。");
        return s.toString();
    }
    private static int clockSeconds(){
        Calendar c=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));
        return c.get(Calendar.HOUR_OF_DAY)*3600+c.get(Calendar.MINUTE)*60+c.get(Calendar.SECOND);
    }
    private void monitorDialog(){
        if(busy||monitoring||destroyed||!foreground)return;
        EditText input=new EditText(this);input.setHint("主板6位股票代码");input.setInputType(InputType.TYPE_CLASS_NUMBER);
        new AlertDialog.Builder(this).setTitle("连续五档观察").setMessage("每30秒请求同一股票快照；仅当日、前台、常规交易时段。挂单变化不是实际成交。")
            .setView(input).setNegativeButton("取消",null).setPositiveButton("开始",(d,w)->startMonitor(input.getText().toString().trim())).show();
    }
    private void startMonitor(String stock){
        if(busy||monitoring||destroyed||!foreground)return;
        String day=date.getText().toString().trim(),token=key.getText().toString().trim();
        if(!stock.matches("(60|00)[0-9]{4}")||token.isEmpty()||!day.equals(today())||!inMarketWindow()||DepthMonitor.session(clockSeconds())==0){status.setText("仅当日常规交易时段；请输入有效股票代码和密钥");return;}
        auto.setChecked(false);auto.setEnabled(false);
        monitorStock=stock;monitorDay=day;monitorToken=token;monitor.reset();monitorGeneration++;monitorErrors=0;monitoring=true;
        monitorButton.setText("停止连续观察");refresh.setEnabled(false);auctionButton.setEnabled(false);depthButton.setEnabled(false);
        output.setText("");pollDepth();
    }
    private void stopMonitor(String reason){
        ui.removeCallbacks(monitorTick);
        if(!monitoring)return;
        monitoring=false;monitorGeneration++;monitor.reset();monitorToken="";
        monitorButton.setText("连续五档观察");auto.setEnabled(true);
        refresh.setEnabled(!busy);auctionButton.setEnabled(!busy);depthButton.setEnabled(!busy);
        status.setText(reason);
    }
    private void pollDepth(){
        if(!monitoring||destroyed)return;
        if(!foreground||!monitorDay.equals(today())||!monitorDay.equals(date.getText().toString().trim())||!monitorToken.equals(key.getText().toString().trim())||!inMarketWindow()||DepthMonitor.session(clockSeconds())==0){
            stopMonitor("日期、密钥、页面或交易时段改变，连续观察停止");return;
        }
        if(busy){ui.postDelayed(monitorTick,30000);return;}
        busy=true;status.setText("连续五档查询中："+monitorStock);
        final String stock=monitorStock,token=monitorToken,day=monitorDay;
        final int gen=monitorGeneration;
        worker.execute(()->{
            DepthMonitor.Snapshot snap=null;String report="",err="";boolean fatal=false;
            try{
                JSONObject p=getJson("orderbook?code="+stock,token);report=bookReport(p,stock);
                JSONObject d=data(p);double b=0,a=0;
                JSONArray bids=d.getJSONArray("bid"),asks=d.getJSONArray("ask");
                for(int i=0;i<5;i++){b+=number(bids.getJSONObject(i),"volume");a+=number(asks.getJSONObject(i),"volume");}
                snap=new DepthMonitor.Snapshot(DepthResearch.second(d.optString("time")),number(d,"price"),b,a);
            }catch(Exception e){err=safeError(e);fatal=authStop(e);}
            final DepthMonitor.Snapshot s=snap;final String result=report,error=err;final boolean stop=fatal;
            ui.post(()->{
                if(destroyed)return;
                busy=false;
                if(!monitoring||gen!=monitorGeneration){if(!monitoring){refresh.setEnabled(true);auctionButton.setEnabled(true);depthButton.setEnabled(true);}return;}
                if(!foreground||!day.equals(today())||!day.equals(date.getText().toString().trim())||!token.equals(key.getText().toString().trim())||!inMarketWindow()||DepthMonitor.session(clockSeconds())==0){stopMonitor("查询条件或交易时段改变，连续观察停止");return;}
                if(s==null){
                    monitor.reset();monitorErrors++;output.setText("五档校验失败："+error+"\n旧快照不参与比较");
                    if(stop||monitorErrors>=3){stopMonitor("授权、频率限制或连续3次失败，监控停止");return;}
                }else{
                    monitorErrors=0;DepthMonitor.Change ch=monitor.accept(day,clockSeconds(),s);
                    String line;
                    switch(ch.state){
                        case "COMPARABLE":line="相邻快照变化（非成交资金）\n价格变化 "+fmt(ch.pricePct)+"%\n买量变化 "+fmt(ch.bidDelta)+" / 卖量变化 "+fmt(ch.askDelta)+"\n买量占比变化 "+fmt(ch.shareDelta)+"个百分点";break;
                        case "DUPLICATE_TIME":line="重复行情时间：不计算增量";break;
                        case "TIME_REVERSED":line="行情时间倒退：已清空基准";break;
                        case "CLOCK_UNVERIFIED":line="行情时间与北京时间或交易时段不符：不计算增量";break;
                        default:line="建立新基准，等待下一有效快照";
                    }
                    output.setText(stock+" "+day+"\n"+line+"\n\n"+result);
                }
                status.setText("请求结束："+requestClock()+"；30秒后再请求");
                ui.postDelayed(monitorTick,30000);
            });
        });
    }
    private void depthDialog(){
        if(busy||monitoring||destroyed||!foreground)return;
        LinearLayout inputs=new LinearLayout(this);inputs.setOrientation(LinearLayout.VERTICAL);
        EditText stock=new EditText(this),offset=new EditText(this);
        stock.setHint("主板股票代码（6位）");stock.setInputType(InputType.TYPE_CLASS_NUMBER);
        offset.setHint("逐笔起始序号");offset.setInputType(InputType.TYPE_CLASS_NUMBER);offset.setText("0");
        inputs.addView(stock);inputs.addView(offset);
        new AlertDialog.Builder(this).setTitle("查询指定股票").setMessage("交易日期取主界面；五档仅查当日最新快照，逐笔按序号分页，每页最多500条。")
            .setView(inputs).setNegativeButton("取消",null).setPositiveButton("查询",(dialog,which)->{
                int start;
                try{start=Integer.parseInt(offset.getText().toString().trim());}catch(Exception e){status.setText("序号无效");return;}
                loadDepth(stock.getText().toString().trim(),start);
            }).show();
    }
    private void loadDepth(String stock,int start){
        if(busy||monitoring||destroyed||!foreground)return;
        final String token=key.getText().toString().trim(),day=date.getText().toString().trim();
        if(token.isEmpty()||!stock.matches("(60|00)[0-9]{4}")||start<0||start>1000000||!validDate(day)||day.compareTo(today())>0){status.setText("请检查密钥、主板代码、日期与起始序号");return;}
        auto.setChecked(false);busy=true;refresh.setEnabled(false);auctionButton.setEnabled(false);depthButton.setEnabled(false);
        output.setText("");status.setText("盘口与逐笔查询中（自动刷新暂停）");
        worker.execute(()->{
            StringBuilder out=new StringBuilder(stock+"  "+day+"\n只读观察，不产生交易信号。\n\n");
            boolean stop=false;
            if(day.equals(today())){
                try{out.append(bookReport(getJson("orderbook?code="+stock,token),stock));}
                catch(Exception ex){out.append("五档未通过校验：").append(safeError(ex)).append("\n");stop=authStop(ex);}
            }else out.append("历史日期不查询五档，以免混入当日快照。\n");
            if(!stop&&!destroyed){
                try{out.append("\n").append(tapeReport(getJson("trade?code="+stock+"&date="+day+"&start="+start+"&count=500",token),stock,day,start));}
                catch(Exception ex){out.append("\n逐笔未通过校验：").append(safeError(ex));}
            }
            final String result=out.toString(),received=requestClock();
            ui.post(()->{if(!destroyed){busy=false;refresh.setEnabled(true);auctionButton.setEnabled(true);depthButton.setEnabled(true);
                if(foreground&&day.equals(date.getText().toString().trim())&&token.equals(key.getText().toString().trim())){output.setText(result);status.setText("请求结束："+received+"；非行情更新时间");}
                else{output.setText("");status.setText("查询条件已改变，请重新查询");}
            }});
        });
    }
    static boolean authStop(Exception e){return e instanceof IOException&&Arrays.asList("HTTP 401","HTTP 403","HTTP 429").contains(e.getMessage());}
    static String safeError(Exception e){return e instanceof IOException&&e.getMessage()!=null&&e.getMessage().matches("HTTP [0-9]{3}")?e.getMessage():"数据缺失或格式不符";}
    static JSONObject data(JSONObject p)throws JSONException{if(p.optInt("code",-1)!=0)throw new JSONException("provider");return p.getJSONObject("data");}
    static String symbol(String stock){return (stock.startsWith("60")?"sh":"sz")+stock;}
    static String fmt(double x){return DepthResearch.finite(x)?String.format(Locale.US,"%.2f",x):"不可计算";}
    static String bookReport(JSONObject p,String stock)throws JSONException{
        JSONObject d=data(p);
        if(!stock.equals(d.optString("code"))||!symbol(stock).equalsIgnoreCase(d.optString("symbol")))throw new JSONException("identity");
        String t=d.optString("time");if(DepthResearch.second(t)<0)throw new JSONException("time");
        double latest=number(d,"price");if(latest<=0)throw new JSONException("price");
        JSONArray bids=d.getJSONArray("bid"),asks=d.getJSONArray("ask");
        if(bids.length()!=5||asks.length()!=5)throw new JSONException("levels");
        double[] bp=new double[5],bv=new double[5],ap=new double[5],av=new double[5];
        for(int i=0;i<5;i++){
            JSONObject b=bids.getJSONObject(i),a=asks.getJSONObject(i);
            bp[i]=number(b,"price");bv[i]=number(b,"volume");ap[i]=number(a,"price");av[i]=number(a,"volume");
        }
        DepthResearch.Book x=DepthResearch.book(bp,bv,ap,av);
        StringBuilder s=new StringBuilder("五档快照（日期未独立验证）\n行情时间原值 "+t+"；最新价 "+fmt(latest)+"\n服务时间 "+field(p,"timestamp")+"\n");
        for(int i=4;i>=0;i--)s.append("卖"+(i+1)+"  "+fmt(ap[i])+"  "+fmt(av[i])+"\n");
        for(int i=0;i<5;i++)s.append("买"+(i+1)+"  "+fmt(bp[i])+"  "+fmt(bv[i])+"\n");
        s.append("五档买量 "+fmt(x.bids)+" / 卖量 "+fmt(x.asks)+"（接口原始单位）\n买量占比 "+fmt(x.buyShare)+"%\n买卖一价差 "+fmt(x.spread)+"元\n挂单可撤销，不等于成交资金；未确认行情新鲜度。\n");
        return s.toString();
    }
    static String tapeReport(JSONObject p,String stock,String day,int start)throws JSONException{
        JSONObject d=data(p);
        if(!symbol(stock).equalsIgnoreCase(d.optString("symbol"))||!day.equals(d.optString("date").replace("-","")))throw new JSONException("identity");
        JSONArray a=d.getJSONArray("items");if(d.optInt("count",-1)!=a.length()||a.length()>500)throw new JSONException("count");
        DepthResearch.Tape tape=new DepthResearch.Tape();
        String first="",last="";
        for(int i=0;i<a.length();i++){
            JSONObject v=a.getJSONObject(i);String t=v.optString("time");double side=number(v,"status");
            if(side!=Math.floor(side)||side<Integer.MIN_VALUE||side>Integer.MAX_VALUE)throw new JSONException("status");
            tape.add(t,number(v,"price"),number(v,"volume"),(int)side);
            if(i==0)first=t;last=t;
        }
        return "逐笔成交（指定页，非最近500笔或全天）\n数据日期 "+day+"；请求起点 "+start+"；返回 "+a.length()+"笔\n时间范围 "+(a.length()==0?"无":first+"～"+last)+"\n买方向 "+fmt(tape.buyLots)+"手 / 卖方向 "+fmt(tape.sellLots)+"手\n中性 "+fmt(tape.neutralLots)+"手；盘后 "+fmt(tape.afterLots)+"手；未知 "+fmt(tape.unknownLots)+"手\n方向已分类成交量比例 "+fmt(tape.directionalCoverage())+"%\n已分类买方向金额占比 "+fmt(tape.buyShare())+"%\n买/卖方向估算成交额 "+fmt(tape.buyValue)+" / "+fmt(tape.sellValue)+"元（文档单位100股/手）\n不等于主力净流入，不能证明连续承接。分页完整性及单位仍待实测核验。";
    }
    static boolean validDate(String d){
        if(!d.matches("[0-9]{8}"))return false;
        try{SimpleDateFormat f=new SimpleDateFormat("yyyyMMdd",Locale.US);f.setLenient(false);return d.equals(f.format(f.parse(d)));}catch(Exception e){return false;}
    }
    private static JSONObject request(String endpoint,String day,String token)throws Exception{
        return request(endpoint,day,token,null);
    }
    private static JSONObject request(String endpoint,String day,String token,String stock)throws Exception{
        if(!validDate(day)||stock!=null&&!stock.matches("[0-9]{6}"))throw new IOException("请求参数无效");
        return getJson(endpoint+"?date="+day+(stock==null?"":"&code="+stock),token);
    }
    private static JSONObject getJson(String query,String token)throws Exception{
        URL url=new URL("https://klineapi.com/v1/"+query);
        HttpURLConnection conn=(HttpURLConnection)url.openConnection();
        conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(12000);conn.setReadTimeout(15000);
        conn.setRequestProperty("X-API-Key",token);conn.setRequestProperty("Accept","application/json");
        try{
            int code=conn.getResponseCode();
            if(code!=200)throw new IOException("HTTP "+code);
            try(InputStream in=conn.getInputStream();ByteArrayOutputStream buf=new ByteArrayOutputStream()){
                byte[] block=new byte[8192];int n;
                while((n=in.read(block))!=-1){if(buf.size()+n>4000000)throw new IOException("响应超限");buf.write(block,0,n);}
                return new JSONObject(new String(buf.toByteArray(),StandardCharsets.UTF_8));
            }
        }finally{conn.disconnect();}
    }
    static JSONArray validated(JSONObject payload,String date)throws JSONException{
        if(payload.optInt("code",-1)!=0)throw new JSONException("provider");
        JSONObject data=payload.getJSONObject("data");
        if(!date.equals(data.optString("date").replace("-","")))throw new JSONException("date");
        JSONArray rows=data.getJSONArray("items");
        if(data.optInt("count",-1)!=rows.length())throw new JSONException("count");
        HashSet<String> seen=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            String c=rows.getJSONObject(i).optString("code");
            if(!c.matches("[0-9]{6}")||!seen.add(c))throw new JSONException("code");
        }
        return rows;
    }
    static String field(JSONObject r,String k){
        Object v=r.opt(k);
        return v==null||v==JSONObject.NULL||v.toString().trim().isEmpty()?"缺失":v.toString();
    }
    static String render(JSONObject pool,JSONObject ladder,String day)throws JSONException{
        JSONArray a=validated(pool,day),b=validated(ladder,day);
        StringBuilder s=new StringBuilder("数据日期："+day+"\n涨停池："+a.length()+"只 · 连板天梯："+b.length()+"只\n\n");
        ArrayList<JSONObject> rows=new ArrayList<>();
        for(int i=0;i<a.length();i++)rows.add(a.getJSONObject(i));
        rows.sort((x,y)->Integer.compare(y.optInt("lianban",-1),x.optInt("lianban",-1)));
        s.append("涨停观察（按连板数排列，不代表推荐）\n");
        for(JSONObject r:rows){
            s.append(field(r,"code")).append(" ").append(field(r,"name")).append("  连板 ").append(field(r,"lianban"))
             .append("\n行业 ").append(field(r,"industry")).append("  价格 ").append(field(r,"price"))
             .append("\n首次 ").append(field(r,"fbt")).append("  最后 ").append(field(r,"lbt"))
             .append("  炸板 ").append(field(r,"zbc")).append("\n封单资金原值 ").append(field(r,"zj")).append("（单位待核验）\n\n");
        }
        s.append("连板天梯（接口原始记录）\n");
        for(int i=0;i<b.length();i++){JSONObject r=b.getJSONObject(i);s.append(field(r,"code")).append(" ").append(field(r,"name")).append("  ").append(field(r,"lianban")).append("板\n");}
        return s.toString();
    }
    @Override protected void onStart(){super.onStart();foreground=true;if(auto!=null&&auto.isChecked()){ui.removeCallbacks(tick);ui.post(tick);}}
    @Override protected void onStop(){foreground=false;ui.removeCallbacks(tick);stopMonitor("页面离开，连续观察已停止");super.onStop();}
    @Override protected void onDestroy(){destroyed=true;worker.shutdownNow();ui.removeCallbacksAndMessages(null);super.onDestroy();}
}
