package cn.stockassistant.pro;

import android.app.*;
import android.content.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import java.security.KeyStore;
import android.util.Base64;

public final class StockDeskActivity extends Activity {
    static final int BG=0xfff2f5f9,WHITE=0xffffffff,INK=0xff172538,MUTED=0xff65758a,BLUE=0xff2455d6,RED=0xffc92938,GREEN=0xff07844d,LINE=0xffe1e7ef;
    final Handler ui=new Handler(Looper.getMainLooper());
    final ExecutorService net=Executors.newSingleThreadExecutor();
    final LinkedHashSet<String> watch=new LinkedHashSet<>();
    final LinkedHashMap<String,DeskPosition> positions=new LinkedHashMap<>();
    final Map<String,Quote> quotes=new HashMap<>();
    final ArrayList<Double> samples=new ArrayList<>();
    final ArrayList<String> sampleTimes=new ArrayList<>();
    SharedPreferences prefs;
    LinearLayout root,body,nav;
    TextView title,sub,status;
    String token="",tab="market",detail="",day="",marketMessage="尚未查询",positionsDay="";
    boolean marketLoaded=false,poolLoaded=false,ladderLoaded=false;
    String poolDay="",ladderDay="",poolNote="",ladderNote="",breadthNote="";
    JSONObject breadth=null;
    JSONArray pool=new JSONArray(),ladder=new JSONArray();
    volatile int serial=0;int errors=0;boolean foreground=false,loading=false,monitoring=false,dead=false;
    String detailMessage="";
    final Runnable tick=()->{if(monitoring&&foreground&&!dead&&"detail".equals(tab)&&marketSession())loadDetail(true);else stopMonitor();};
    static final class Quote {
        final String code,name,time;final double price;final double[] bp,bv,ap,av;
        Quote(String c,String n,String t,double p,double[] b,double[] q,double[] a,double[] v){code=c;name=n;time=t;price=p;bp=b;bv=q;ap=a;av=v;}
    }
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        getWindow().setStatusBarColor(BLUE);getWindow().setNavigationBarColor(WHITE);
        prefs=getSharedPreferences("stock_desk_v2",MODE_PRIVATE);day=today();positionsDay=prefs.getString("positions_day","");
        try{JSONArray a=new JSONArray(prefs.getString("watch","[]"));for(int i=0;i<a.length();i++){String c=a.getString(i);if(validCode(c))watch.add(c);}}catch(Exception ignored){}
        try{JSONArray a=new JSONArray(prefs.getString("positions","[]"));for(int i=0;i<a.length();i++){JSONObject p=a.getJSONObject(i);DeskPosition v=new DeskPosition(p.getString("code"),p.getInt("shares"),positionsDay.equals(today())?p.getInt("sellable"):0,p.getDouble("cost"));positions.put(v.code,v);}}catch(Exception ignored){}
        positionsDay=today();saveLocal();
        try{token=readKey();}catch(Exception e){token="";marketMessage="保存的密钥不可用，请重新设置";}
        render();
    }
    @Override protected void onStart(){super.onStart();foreground=true;if(!positionsDay.equals(today())){for(DeskPosition p:new ArrayList<>(positions.values()))positions.put(p.code,new DeskPosition(p.code,p.shares,0,p.cost));positionsDay=today();saveLocal();drawBody();}if("market".equals(tab)&&!marketLoaded&&!token.isEmpty())loadMarket();}
    @Override protected void onStop(){foreground=false;stopMonitor();serial++;loading=false;super.onStop();}
    @Override protected void onDestroy(){dead=true;ui.removeCallbacksAndMessages(null);net.shutdownNow();super.onDestroy();}
    @Override public void onBackPressed(){if("detail".equals(tab)){switchTab("watch");}else if(!"market".equals(tab)){switchTab("market");}else super.onBackPressed();}
    int dp(float n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    TextView txt(String s,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(color);if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);return t;}
    GradientDrawable bg(int color,int radius){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
    LinearLayout col(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
    LinearLayout row(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.HORIZONTAL);l.setGravity(Gravity.CENTER_VERTICAL);return l;}
    void space(LinearLayout l,int h){View v=new View(this);l.addView(v,new LinearLayout.LayoutParams(-1,dp(h)));}
    void line(LinearLayout l){View v=new View(this);v.setBackgroundColor(LINE);l.addView(v,new LinearLayout.LayoutParams(-1,dp(1)));}
    TextView button(String s,boolean primary,Runnable action){TextView t=txt(s,14,primary?WHITE:BLUE,true);t.setGravity(Gravity.CENTER);t.setPadding(dp(12),dp(11),dp(12),dp(11));t.setBackground(bg(primary?BLUE:0xffe8efff,9));t.setClickable(true);t.setOnClickListener(v->action.run());return t;}
    void pair(LinearLayout l,View a,View b){LinearLayout r=row();r.addView(a,new LinearLayout.LayoutParams(0,-2,1));Space sp=new Space(this);r.addView(sp,new LinearLayout.LayoutParams(dp(8),1));r.addView(b,new LinearLayout.LayoutParams(0,-2,1));l.addView(r);}
    LinearLayout card(String heading){LinearLayout l=col();l.setPadding(dp(14),dp(13),dp(14),dp(13));l.setBackground(bg(WHITE,12));LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.bottomMargin=dp(10);body.addView(l,p);if(!heading.isEmpty()){l.addView(txt(heading,16,INK,true));space(l,10);}return l;}
    void small(LinearLayout l,String s){l.addView(txt(s,12,MUTED,false));}
    void empty(String head,String description,Runnable action,String label){LinearLayout l=card(head);l.addView(txt(description,14,MUTED,false));if(action!=null){space(l,12);l.addView(button(label,true,action));}}
    void switchTab(String t){stopMonitor();serial++;loading=false;tab=t;render();if("market".equals(t)&&!token.isEmpty()&&(!day.equals(today())||!marketLoaded)){if(!day.equals(today())){day=today();resetMarket();}loadMarket();}}
    void render(){
        root=col();root.setBackgroundColor(BG);
        LinearLayout head=col();head.setBackgroundColor(BLUE);head.setPadding(dp(17),dp(15),dp(17),dp(13));
        title=txt("智投 · 股票助手",22,WHITE,true);head.addView(title);
        String s="market".equals(tab)?"市场观察  /  "+day:"watch".equals(tab)?"自选股  /  点击查看行情":"hold".equals(tab)?"持仓管理  /  手动登记":"detail".equals(tab)?"个股详情  /  "+detail:"设置  /  数据与研究";
        sub=txt(s,13,0xffe2e9ff,false);head.addView(sub);root.addView(head);
        status=txt("",12,MUTED,false);status.setPadding(dp(14),dp(6),dp(14),dp(5));root.addView(status);
        ScrollView sc=new ScrollView(this);sc.setFillViewport(true);
        body=col();body.setPadding(dp(12),dp(6),dp(12),dp(8));sc.addView(body);root.addView(sc,new LinearLayout.LayoutParams(-1,0,1));
        nav=row();nav.setBackgroundColor(WHITE);
        for(String[] a:new String[][]{{"market","市场"},{"watch","自选"},{"hold","持仓"},{"settings","设置"}}){
            TextView n=txt(a[1],14,a[0].equals(tab)?BLUE:MUTED,true);n.setGravity(Gravity.CENTER);n.setPadding(0,dp(17),0,dp(17));n.setOnClickListener(v->switchTab(a[0]));nav.addView(n,new LinearLayout.LayoutParams(0,-2,1));
        }
        root.addView(nav);setContentView(root);
        drawBody();
    }
    void drawBody(){
        if(body==null)return;body.removeAllViews();
        status.setText(loading?"正在读取数据…":token.isEmpty()?"未连接 KLineAPI · 请先设置密钥":"已配置密钥 · 只读行情与研究");
        switch(tab){case "watch":drawWatch();break;case "hold":drawHold();break;case "detail":drawDetail();break;case "settings":drawSettings();break;default:drawMarket();}
    }
    void drawMarket(){
        if(token.isEmpty()){empty("连接行情","先在设置中输入 KLineAPI 密钥，配置后可自动加载涨停池。",()->switchTab("settings"),"配置行情");return;}
        LinearLayout l=card("涨停概览");
        LinearLayout r=row();for(String[] a:new String[][]{{"涨停池",poolLoaded?pool.length()+"":"—"},{"连板池",ladderLoaded?ladder.length()+"":"—"},{"最高连板",maxBoard()}}){
            LinearLayout m=col();m.addView(txt(a[0],12,MUTED,false));m.addView(txt(a[1],25,INK,true));r.addView(m,new LinearLayout.LayoutParams(0,-2,1));
        }l.addView(r);space(l,8);small(l,marketMessage);small(l,"涨停池："+poolNote);small(l,"连板池："+ladderNote);space(l,10);
        pair(l,button(loading?"正在刷新…":"刷新市场",true,this::loadMarket),button("选择日期",false,this::dateDialog));
        if(day.equals(today())){LinearLayout m=card("全市场涨跌家数");if(breadth!=null){LinearLayout rr=row();for(String[] z:new String[][]{{"上涨",field(breadth,"up")},{"下跌",field(breadth,"down")},{"平盘",field(breadth,"flat")}}){LinearLayout a0=col();a0.addView(txt(z[0],12,MUTED,false));a0.addView(txt(z[1],22,z[0].equals("上涨")?RED:z[0].equals("下跌")?GREEN:INK,true));rr.addView(a0,new LinearLayout.LayoutParams(0,-2,1));}m.addView(rr);}small(m,breadthNote.isEmpty()?"等待查询":breadthNote);}
        LinearLayout a=card("涨停股票 · 按连板排序");
        small(a,"数据日期 "+(poolDay.isEmpty()?"未知":poolDay)+" · 观察池，不是推荐榜；点击股票查看盘口。");
        if(pool.length()==0){space(a,10);small(a,poolLoaded?"接口返回0只（非全市场无行情）":"未取得有效涨停池，请查看上方错误。");if(ladderLoaded&&ladder.length()>0){LinearLayout b0=card("连板天梯 · "+ladderDay);for(int i=0;i<ladder.length();i++){JSONObject q=ladder.optJSONObject(i);if(q!=null)stockRow(b0,q.optString("code"),field(q,"name"),field(q,"lianban")+"板",field(q,"price"),RED);}}return;}
        ArrayList<JSONObject> rs=new ArrayList<>();for(int i=0;i<pool.length();i++){JSONObject q=pool.optJSONObject(i);if(q!=null)rs.add(q);}
        rs.sort((x,y)->Integer.compare(y.optInt("lianban",0),x.optInt("lianban",0)));
        for(JSONObject q:rs){String c=q.optString("code"),name=field(q,"name");stockRow(a,c,name,field(q,"industry")+" · "+field(q,"lianban")+"板",field(q,"price"),RED);}
    }
    String maxBoard(){JSONArray rows=ladderLoaded?ladder:pool;if(rows.length()==0)return "—";int v=0;for(int i=0;i<rows.length();i++){JSONObject q=rows.optJSONObject(i);if(q!=null)v=Math.max(v,q.optInt("lianban",0));}return v>0?String.valueOf(v):"—";}
    void stockRow(LinearLayout l,String c,String n,String extra,String price,int color){
        line(l);LinearLayout r=row();r.setPadding(0,dp(11),0,dp(11));
        LinearLayout a=col();a.addView(txt(n,16,INK,true));a.addView(txt(c+" · "+extra,12,MUTED,false));r.addView(a,new LinearLayout.LayoutParams(0,-2,1));
        TextView v=txt(price,16,color,true);r.addView(v);TextView arrow=txt("  ›",20,MUTED,false);r.addView(arrow);
        r.setOnClickListener(x->openDetail(c));l.addView(r);
    }
    void drawWatch(){
        LinearLayout l=card("我的自选 · "+watch.size()+"只");pair(l,button("+ 添加股票",true,this::addWatch),button("刷新自选",false,()->loadQuotes(false)));
        space(l,9);small(l,"自选保存在本机；最近一次查询价格未证明实时性。");
        if(watch.isEmpty()){small(l,"暂无自选。从市场列表点击股票后收藏，或直接输入代码。");return;}
        for(String c:watch){Quote q=quotes.get(c);stockRow(l,c,q==null?c:q.name,q==null?"未查询":"行情时间 "+q.time,q==null?"—":fmt(q.price),INK);}
    }
    void drawHold(){
        LinearLayout l=card("我的持仓 · "+positions.size()+"只");
        double cost=0,pnl=0;int marked=0;
        for(DeskPosition p:positions.values()){cost+=p.cost*p.shares;Quote q=quotes.get(p.code);if(q!=null){marked++;pnl+=p.profit(q.price);}}
        small(l,"已登记持仓成本 "+fmt(cost)+" 元");
        TextView v=txt(marked==0?"—":fmt(pnl)+" 元",26,pnl>=0?RED:GREEN,true);l.addView(v);
        small(l,"参考浮动盈亏（未扣费） · 有报价 "+marked+"/"+positions.size()+" · 价格未确认实时");
        space(l,10);pair(l,button("+ 登记持仓",true,()->positionDialog("")),button("刷新报价",false,()->loadQuotes(true)));
        for(DeskPosition p:positions.values()){LinearLayout a=card(p.code+(quotes.containsKey(p.code)?" "+quotes.get(p.code).name:""));
            small(a,"持仓 "+p.shares+" 股 · 可卖 "+p.sellable+" 股 · 成本 "+fmt(p.cost));
            Quote q=quotes.get(p.code);if(q!=null){double z=p.profit(q.price);a.addView(txt("参考盈亏 "+fmt(z)+" 元",18,z>=0?RED:GREEN,true));small(a,"行情时间 "+q.time);}
            space(a,8);pair(a,button("行情 / 做T测算",true,()->openDetail(p.code)),button("修改持仓",false,()->positionDialog(p.code)));
        }
        if(positions.isEmpty())small(l,"仅手动记录，不会连接证券账户或自动下单。");
    }
    void drawDetail(){
        Quote q=quotes.get(detail);LinearLayout l=card(q==null?detail:q.name+" · "+detail);
        l.addView(txt(q==null?"—":fmt(q.price),32,INK,true));small(l,q==null?"暂无有效报价":"五档行情时间 "+q.time+" · 日期及实时性未独立验证");
        if(!detailMessage.isEmpty())small(l,detailMessage);space(l,10);
        pair(l,button(watch.contains(detail)?"移出自选":"+ 加入自选",false,()->{if(!watch.remove(detail)){if(watch.size()>=30){toast("自选上限30只");return;}watch.add(detail);}saveLocal();drawBody();}),button("刷新盘口",true,()->loadDetail(false)));
        space(l,8);pair(l,button(monitoring?"停止监控":"30秒监控",false,()->{if(monitoring){stopMonitor();drawBody();}else if(!marketSession()){toast("仅常规交易时段可监控");}else{monitoring=true;samples.clear();sampleTimes.clear();errors=0;loadDetail(true);drawBody();}}),button("持仓登记",false,()->positionDialog(detail)));
        if(q!=null){
            LinearLayout chart=card("本次监控价格轨迹");
            small(chart,"仅本机采样，不是完整分时行情；需要至少两个不同时间的有效报价。");
            chart.addView(new PricePlot(),new LinearLayout.LayoutParams(-1,dp(132)));
            LinearLayout book=card("五档盘口");
            try{DepthResearch.Book x=DepthResearch.book(q.bp,q.bv,q.ap,q.av);small(book,"买量占比 "+fmt(x.buyShare)+"% · 价差 "+fmt(x.spread)+" 元");
                LinearLayout ratio=row();ratio.setBackground(bg(LINE,5));if(Double.isFinite(x.buyShare)){View buy=new View(this);buy.setBackgroundColor(RED);View sell=new View(this);sell.setBackgroundColor(GREEN);if(x.buyShare>0)ratio.addView(buy,new LinearLayout.LayoutParams(0,dp(7),(float)x.buyShare));if(x.buyShare<100)ratio.addView(sell,new LinearLayout.LayoutParams(0,dp(7),(float)(100-x.buyShare)));}book.addView(ratio);space(book,8);
                for(int i=4;i>=0;i--)bookLine(book,"卖"+(i+1),q.ap[i],q.av[i],GREEN);
                line(book);for(int i=0;i<5;i++)bookLine(book,"买"+(i+1),q.bp[i],q.bv[i],RED);
                small(book,"委托量为原始单位，不代表真实资金流。");
            }catch(Exception e){small(book,"盘口顺序或价格校验失败，暂不计算。");}
        }
        DeskPosition p=positions.get(detail);
        LinearLayout t=card("持仓做T测算");
        if(p==null){small(t,"先登记持仓及今日可卖数量，再测算费用与盈亏平衡价。");}
        else{small(t,"可卖 "+p.sellable+" 股 · 参考半仓做T "+p.tQuantity()+" 股");if(q!=null&&p.tQuantity()>0){double b=p.breakEven(q.price,p.tQuantity());t.addView(txt("正T费用保本卖价 "+fmt(b),19,INK,true));small(t,"假设买价为当前快照，按最低佣金5元及既定费率估算，不含滑点；不是交易建议。");}else small(t,"不足一手半仓或暂无报价，不生成测算。");}
        small(t,"做T策略仍在独立回测，未启用自动信号或下单。");
    }
    void bookLine(LinearLayout l,String n,double p,double v,int color){LinearLayout r=row();r.setPadding(0,dp(3),0,dp(3));r.addView(txt(n,13,MUTED,false),new LinearLayout.LayoutParams(0,-2,1));r.addView(txt(p==0?"—":fmt(p),15,color,true),new LinearLayout.LayoutParams(0,-2,1));TextView z=txt(v==0?"—":fmt(v),13,INK,false);z.setGravity(Gravity.END);r.addView(z,new LinearLayout.LayoutParams(0,-2,1));l.addView(r);}
    final class PricePlot extends View {
        Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);PricePlot(){super(StockDeskActivity.this);}
        @Override protected void onDraw(Canvas c){super.onDraw(c);int w=getWidth(),h=getHeight();p.setColor(LINE);p.setStrokeWidth(dp(1));for(int i=0;i<4;i++)c.drawLine(dp(6),h*i/4f,w-dp(6),h*i/4f,p);
            if(samples.size()<2){p.setColor(MUTED);p.setTextSize(dp(13));c.drawText("等待有效行情样本",dp(10),h/2f,p);return;}
            double lo=Collections.min(samples),hi=Collections.max(samples);double span=Math.max(.01,hi-lo);Path path=new Path();for(int i=0;i<samples.size();i++){float x=dp(7)+(w-dp(14))*i/(float)(samples.size()-1);float y=dp(10)+(float)((hi-samples.get(i))/span)*(h-dp(26));if(i==0)path.moveTo(x,y);else path.lineTo(x,y);}
            p.setColor(BLUE);p.setStrokeWidth(dp(2));p.setStyle(Paint.Style.STROKE);c.drawPath(path,p);p.setStyle(Paint.Style.FILL);p.setColor(MUTED);p.setTextSize(dp(10));c.drawText(sampleTimes.get(0),dp(6),h-dp(3),p);String t=sampleTimes.get(sampleTimes.size()-1);c.drawText(t,w-dp(6)-p.measureText(t),h-dp(3),p);
        }
    }
    void drawSettings(){
        LinearLayout l=card("行情连接");small(l,token.isEmpty()?"尚未配置密钥":"密钥已加载 · 不显示明文");space(l,10);l.addView(button("设置 KLineAPI 密钥",true,this::keyDialog));space(l,8);l.addView(button("清除本机密钥",false,()->{token="";prefs.edit().remove("key_cipher").remove("key_iv").apply();serial++;loading=false;resetMarket();quotes.clear();drawBody();}));
        LinearLayout a=card("专业研究工具");small(a,"保留旧版竞价、逐笔成交及历史查询功能。");space(a,8);a.addView(button("打开研究工作台",false,()->{Intent i=new Intent(this,LeaderWatchActivity.class);i.putExtra("session_key",token);startActivity(i);}));
        LinearLayout b=card("关于");small(b,"StockAssistant Pro V2.0.1 · 行情观察和手动持仓。策略尚未通过正式验收，不提供自动下单；无后台推送。");
    }
    void keyDialog(){
        LinearLayout l=col();l.setPadding(dp(18),0,dp(18),0);EditText e=new EditText(this);e.setSingleLine();e.setHint("KLineAPI 密钥");e.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);e.setSaveEnabled(false);l.addView(e);
        CheckBox cb=new CheckBox(this);cb.setText("使用 Android Keystore 加密保存");cb.setChecked(true);l.addView(cb);
        new AlertDialog.Builder(this).setTitle("连接行情").setView(l).setNegativeButton("取消",null).setPositiveButton("保存",(d,w)->{
            String k=e.getText().toString().trim();if(k.isEmpty()){toast("请输入密钥");return;}token=k;serial++;loading=false;resetMarket();quotes.clear();prefs.edit().remove("key_cipher").remove("key_iv").apply();
            if(cb.isChecked())try{storeKey(k);}catch(Exception ex){toast("加密保存失败，仅本次使用");}
            switchTab("market");
        }).show();
    }
    javax.crypto.SecretKey keyStoreKey()throws Exception{
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
        String alias="stock_desk_api_v2";if(ks.containsAlias(alias))return (javax.crypto.SecretKey)ks.getKey(alias,null);
        KeyGenerator kg=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");kg.init(new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());return kg.generateKey();
    }
    void storeKey(String s)throws Exception{Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.ENCRYPT_MODE,keyStoreKey());prefs.edit().putString("key_cipher",Base64.encodeToString(c.doFinal(s.getBytes(StandardCharsets.UTF_8)),Base64.NO_WRAP)).putString("key_iv",Base64.encodeToString(c.getIV(),Base64.NO_WRAP)).apply();}
    String readKey()throws Exception{String p=prefs.getString("key_cipher",""),v=prefs.getString("key_iv","");if(p.isEmpty()||v.isEmpty())return "";Cipher c=Cipher.getInstance("AES/GCM/NoPadding");c.init(Cipher.DECRYPT_MODE,keyStoreKey(),new GCMParameterSpec(128,Base64.decode(v,Base64.DEFAULT)));return new String(c.doFinal(Base64.decode(p,Base64.DEFAULT)),StandardCharsets.UTF_8);}
    void saveLocal(){JSONArray a=new JSONArray(),b=new JSONArray();for(String c:watch)a.put(c);for(DeskPosition p:positions.values()){try{JSONObject j=new JSONObject();j.put("code",p.code);j.put("shares",p.shares);j.put("sellable",p.sellable);j.put("cost",p.cost);b.put(j);}catch(JSONException e){throw new IllegalStateException(e);}}prefs.edit().putString("watch",a.toString()).putString("positions",b.toString()).putString("positions_day",positionsDay).apply();}
    void addWatch(){EditText e=new EditText(this);e.setHint("6位主板代码");e.setInputType(InputType.TYPE_CLASS_NUMBER);new AlertDialog.Builder(this).setTitle("添加自选").setView(e).setNegativeButton("取消",null).setPositiveButton("添加",(d,w)->{String c=e.getText().toString().trim();if(!validCode(c)){toast("仅支持沪深主板代码");return;}if(watch.size()>=30&&!watch.contains(c)){toast("自选上限30只");return;}watch.add(c);saveLocal();drawBody();}).show();}
    void positionDialog(String c){
        LinearLayout l=col();l.setPadding(dp(18),0,dp(18),0);EditText code=new EditText(this),q=new EditText(this),s=new EditText(this),p=new EditText(this);
        String[] hints={"股票代码","持股数量","今日可卖数量（以券商为准）","成本价"};EditText[] es={code,q,s,p};for(int i=0;i<4;i++){es[i].setHint(hints[i]);es[i].setInputType(i==3?InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL:InputType.TYPE_CLASS_NUMBER);l.addView(es[i]);}
        code.setText(c);if(!c.isEmpty())code.setEnabled(false);DeskPosition old=positions.get(c);if(old!=null){q.setText(""+old.shares);s.setText(""+old.sellable);p.setText(""+old.cost);}
        AlertDialog.Builder b=new AlertDialog.Builder(this).setTitle("手动持仓登记").setMessage("每日核对可卖数量，跨日归零待确认，不自动推断券商持仓。").setView(l).setNegativeButton("取消",null).setPositiveButton("保存",(d,w)->{try{DeskPosition v=new DeskPosition(code.getText().toString().trim(),Integer.parseInt(q.getText().toString()),Integer.parseInt(s.getText().toString()),Double.parseDouble(p.getText().toString()));positions.put(v.code,v);saveLocal();drawBody();}catch(Exception e){toast("输入无效：请检查代码、股数、成本和可卖数量");}});
        if(old!=null)b.setNeutralButton("删除",(d,w)->{positions.remove(c);saveLocal();drawBody();});b.show();
    }
    void dateDialog(){EditText e=new EditText(this);e.setInputType(InputType.TYPE_CLASS_NUMBER);e.setText(day);new AlertDialog.Builder(this).setTitle("查询日期 YYYYMMDD").setView(e).setNegativeButton("取消",null).setPositiveButton("查询",(d,w)->{String s=e.getText().toString().trim();if(!LeaderWatchActivity.validDate(s)||s.compareTo(today())>0){toast("日期无效");return;}day=s;serial++;loading=false;resetMarket();loadMarket();}).show();}
    void openDetail(String c){if(!validCode(c)){toast("暂支持沪深主板股票详情");return;}stopMonitor();serial++;loading=false;tab="detail";detail=c;samples.clear();sampleTimes.clear();detailMessage="";render();loadDetail(false);}
    boolean ready(){if(token.isEmpty()){toast("请先设置密钥");return false;}return foreground&&!dead&&!loading;}
    void resetMarket(){
        pool=new JSONArray();ladder=new JSONArray();breadth=null;
        marketLoaded=poolLoaded=ladderLoaded=false;
        poolDay=ladderDay=poolNote=ladderNote=breadthNote="";
        marketMessage="尚未查询";
    }
    static final class MarketResult{
        JSONArray rows;String date="",note="";boolean stop=false;
    }
    static boolean fatal(Exception e){return e instanceof IOException&&Arrays.asList("HTTP 401","HTTP 403","HTTP 429").contains(e.getMessage());}
    static String marketError(Exception e){
        if(e instanceof SocketTimeoutException)return "连接或读取超时";
        if(e instanceof UnknownHostException)return "域名解析失败，请检查网络";
        if(e instanceof javax.net.ssl.SSLException)return "HTTPS证书或系统时间异常";
        String m=e.getMessage();
        if(e instanceof IOException&&"HTTP 401".equals(m))return "HTTP 401：密钥无效或已过期";
        if(e instanceof IOException&&"HTTP 403".equals(m))return "HTTP 403：权限不足";
        if(e instanceof IOException&&"HTTP 429".equals(m))return "HTTP 429：请求频率或额度限制";
        if(e instanceof IOException&&m!=null&&m.matches("HTTP [0-9]{3}"))return m;
        if(e instanceof JSONException&&"provider".equals(m))return "接口返回业务错误";
        if(e instanceof JSONException&&"date".equals(m))return "接口数据日期不匹配";
        if(e instanceof JSONException&&"count".equals(m))return "接口数量校验失败";
        return "网络或响应格式校验失败";
    }
    static MarketResult marketPool(String endpoint,String d,String k,boolean latest){
        MarketResult r=new MarketResult();
        try{
            JSONObject p=request(MarketQuery.path(endpoint,d,latest),k);
            JSONObject data=LeaderWatchActivity.data(p);
            String actual=data.optString("date").replace("-","");
            if(!LeaderWatchActivity.validDate(actual)||!MarketQuery.accept(d,actual,latest))throw new JSONException("date");
            r.rows=LeaderWatchActivity.validated(p,actual);r.date=actual;
            r.note=actual+(actual.equals(d)?" · 查询成功":" · 非今日数据，接口最新返回")+" · "+clock();
        }catch(Exception e){r.note=marketError(e);r.stop=fatal(e);}
        return r;
    }
    void loadMarket(){
        if(!ready())return;
        loading=true;final int id=++serial;final String d=day,k=token;final boolean latest=d.equals(today());drawBody();
        net.execute(()->{
            MarketResult a=marketPool("limit_up",d,k,latest),b=new MarketResult();
            JSONObject stats=null;String sm="";
            if(id!=serial||Thread.currentThread().isInterrupted())return;
            if(!a.stop){
                try{Thread.sleep(1100);}catch(InterruptedException e){return;}
                b=marketPool("lianban",d,k,latest);
            }else b.note="授权或额度异常，未请求";
            if(latest&&!a.stop&&!b.stop&&id==serial){
                try{
                    Thread.sleep(1100);
                    JSONObject s=LeaderWatchActivity.data(request("up_down_count",k));
                    for(String key:new String[]{"up","down","flat"}){double v=LeaderWatchActivity.number(s,key);if(v<0||v!=Math.floor(v))throw new JSONException("count");}
                    stats=s;sm="接口时间："+field(s,"servertime")+" · "+clock();
                }catch(InterruptedException e){return;}
                catch(Exception e){sm=marketError(e);}
            }else if(latest)sm="授权或额度异常，未请求";
            final MarketResult x=a,y=b;final JSONObject z=stats;final String note=sm;
            ui.post(()->{if(dead||id!=serial||!foreground)return;loading=false;
                if(x.rows!=null){pool=x.rows;poolDay=x.date;poolLoaded=true;poolNote=x.note;}else poolNote=x.note+(poolLoaded?" · 保留上次数据 "+poolDay:"");
                if(y.rows!=null){ladder=y.rows;ladderDay=y.date;ladderLoaded=true;ladderNote=y.note;}else ladderNote=y.note+(ladderLoaded?" · 保留上次数据 "+ladderDay:"");
                breadth=z;breadthNote=note;marketLoaded=poolLoaded||ladderLoaded||z!=null;
                marketMessage=(x.rows!=null||y.rows!=null||z!=null?"刷新结束":"刷新失败")+" · "+clock()+" · "+(latest?"实时查询模式":"历史查询模式");
                drawBody();
            });
        });
    }
    void loadQuotes(boolean holdings){
        if(!ready())return;List<String> list=new ArrayList<>(holdings?positions.keySet():watch);if(list.isEmpty())return;loading=true;final int id=++serial;final String k=token;drawBody();
        net.execute(()->{Map<String,Quote> result=new HashMap<>();int fail=0;for(String c:list){if(Thread.currentThread().isInterrupted()||id!=serial)break;try{result.put(c,quote(c,k));}catch(Exception e){fail++;if(e instanceof IOException&&Arrays.asList("HTTP 401","HTTP 403","HTTP 429").contains(e.getMessage()))break;}try{Thread.sleep(1100);}catch(InterruptedException e){break;}}
            final int f=fail;ui.post(()->{if(dead||id!=serial||!foreground)return;loading=false;for(String c:list)quotes.remove(c);quotes.putAll(result);drawBody();status.setText("报价成功 "+result.size()+"/"+list.size()+" · 未成功 "+(list.size()-result.size())+" · "+clock());});});
    }
    void loadDetail(boolean loop){
        if(!ready()){if(loop&&monitoring)ui.postDelayed(tick,30000);return;}loading=true;final int id=++serial;final String c=detail,k=token;drawBody();
        net.execute(()->{Quote q=null;String err="";try{q=quote(c,k);}catch(Exception e){err=safe(e);}final Quote v=q;final String e=err;ui.post(()->{
            if(dead||id!=serial||!foreground)return;loading=false;
            if(v!=null){quotes.put(c,v);errors=0;int t=DepthResearch.second(v.time),now=seconds();boolean plausible=marketSession()&&DepthMonitor.session(t)==DepthMonitor.session(now)&&now-t<=120&&t-now<=5;
                if(monitoring&&plausible){int prev=sampleTimes.isEmpty()?-1:DepthResearch.second(sampleTimes.get(sampleTimes.size()-1));if(prev>=0&&(t<prev||t-prev>120)){samples.clear();sampleTimes.clear();prev=-1;}if(t>prev){samples.add(v.price);sampleTimes.add(v.time);if(samples.size()>60){samples.remove(0);sampleTimes.remove(0);}}}
                detailMessage=plausible?"时间合理，仍未确认快照日期":"未通过时效推断，仅作历史参考";
            }else{quotes.remove(c);samples.clear();sampleTimes.clear();errors++;detailMessage="盘口失败："+e;if(errors>=3||e.equals("HTTP 401")||e.equals("HTTP 403")||e.equals("HTTP 429"))stopMonitor();}
            drawBody();if(monitoring&&marketSession())ui.postDelayed(tick,30000);else stopMonitor();
        });});
    }
    void stopMonitor(){monitoring=false;ui.removeCallbacks(tick);}
    static String field(JSONObject d,String key){return LeaderWatchActivity.field(d,key);}
    static boolean validCode(String c){return c!=null&&c.matches("(60|00)[0-9]{4}");}
    static String fmt(double p){return Double.isFinite(p)?String.format(Locale.US,"%.2f",p):"—";}
    void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
    static String safe(Exception e){return e instanceof IOException&&e.getMessage()!=null&&e.getMessage().matches("HTTP [0-9]{3}")?e.getMessage():"网络或数据校验失败";}
    static String today(){SimpleDateFormat f=new SimpleDateFormat("yyyyMMdd",Locale.US);f.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));return f.format(new Date());}
    static String clock(){SimpleDateFormat f=new SimpleDateFormat("HH:mm:ss",Locale.US);f.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));return f.format(new Date())+" 北京时间";}
    static int seconds(){Calendar c=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));return c.get(Calendar.HOUR_OF_DAY)*3600+c.get(Calendar.MINUTE)*60+c.get(Calendar.SECOND);}
    static boolean marketSession(){Calendar c=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));int w=c.get(Calendar.DAY_OF_WEEK);return w>=2&&w<=6&&DepthMonitor.session(seconds())!=0;}
    static Quote quote(String code,String k)throws Exception{
        JSONObject p=request("orderbook?code="+code,k);LeaderWatchActivity.bookReport(p,code);JSONObject d=LeaderWatchActivity.data(p);
        JSONArray b=d.getJSONArray("bid"),a=d.getJSONArray("ask");double[] bp=new double[5],bv=new double[5],ap=new double[5],av=new double[5];
        for(int i=0;i<5;i++){bp[i]=LeaderWatchActivity.number(b.getJSONObject(i),"price");bv[i]=LeaderWatchActivity.number(b.getJSONObject(i),"volume");ap[i]=LeaderWatchActivity.number(a.getJSONObject(i),"price");av[i]=LeaderWatchActivity.number(a.getJSONObject(i),"volume");}
        return new Quote(code,field(d,"name"),d.getString("time"),LeaderWatchActivity.number(d,"price"),bp,bv,ap,av);
    }
    static JSONObject request(String q,String k)throws Exception{
        HttpURLConnection c=(HttpURLConnection)new URL("https://klineapi.com/v1/"+q).openConnection();c.setConnectTimeout(12000);c.setReadTimeout(15000);c.setInstanceFollowRedirects(false);c.setRequestProperty("X-API-Key",k);c.setRequestProperty("Accept","application/json");
        try{int status=c.getResponseCode();if(status!=200)throw new IOException("HTTP "+status);try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){byte[] b=new byte[8192];int n;while((n=in.read(b))!=-1){if(out.size()+n>4000000)throw new IOException("size");out.write(b,0,n);}return new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));}}finally{c.disconnect();}
    }
}
