package com.tgquant.trader;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.View;
import android.view.WindowInsets;
import android.widget.*;
import org.json.*;
import java.net.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.*;

public class MainActivity extends Activity {
    private final int BG=0xff111820, CARD=0xff1b2632, TEXT=0xffedf2f7, MUTED=0xffa8b7c6, GREEN=0xff55d6be, RED=0xffff8585;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private SharedPreferences prefs; private LinearLayout root, content; private TextView status, account; private Button pause, groups, sizing;
    private String endpoint="", token=""; private JSONObject state; private boolean visible=false, busy=false, connected=false; private int page=0, generation=0; private String eventStream=""; private long lastEvent=0;
    private final Runnable poll=new Runnable(){public void run(){if(visible){fetch(null);handler.postDelayed(this,3000);}}};
    private int dp(float n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    private TextView text(String value,int size,int color){TextView t=new TextView(this);t.setText(value);t.setTextSize(size);t.setTextColor(color);t.setTextIsSelectable(true);return t;}
    private LinearLayout vertical(){LinearLayout l=new LinearLayout(this);l.setOrientation(LinearLayout.VERTICAL);return l;}
    private GradientDrawable rounded(int color){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(14));return d;}
    private void add(LinearLayout l,View v){l.addView(v,new LinearLayout.LayoutParams(-1,-2));}
    private Button button(String label,Runnable r){Button b=new Button(this);b.setText(label);b.setAllCaps(false);b.setOnClickListener(v->r.run());return b;}
    @Override public void onCreate(Bundle saved){super.onCreate(saved);prefs=getSharedPreferences("settings",MODE_PRIVATE);endpoint=prefs.getString("endpoint","");
        root=vertical();root.setBackgroundColor(BG);root.setPadding(dp(16),dp(12),dp(16),dp(8));setContentView(root);
        if(android.os.Build.VERSION.SDK_INT>=30) root.setOnApplyWindowInsetsListener((v,i)->{android.graphics.Insets bars=i.getInsets(WindowInsets.Type.systemBars());v.setPadding(dp(16)+bars.left,dp(12)+bars.top,dp(16)+bars.right,dp(8)+bars.bottom);return i;});
        TextView title=text("TG QUANT TRADER",23,TEXT);title.setTypeface(null,Typeface.BOLD);add(root,title);add(root,text("USDT 永续合约  ·  模拟盘 PAPER",13,GREEN));
        NotificationManager nm=getSystemService(NotificationManager.class);nm.createNotificationChannel(new NotificationChannel("trades","模拟交易事件",NotificationManager.IMPORTANCE_DEFAULT));
        status=text("未连接",13,MUTED);add(root,status);account=text("账户净值 — USDT",28,TEXT);account.setPadding(0,dp(14),0,dp(14));add(root,account);
        LinearLayout actions=new LinearLayout(this);pause=button("暂停开仓",()->confirmPause());pause.setEnabled(false);actions.addView(pause,new LinearLayout.LayoutParams(0,-2,1));actions.addView(button("连接设置",()->settings()),new LinearLayout.LayoutParams(0,-2,1));add(root,actions);
        groups=button("Telegram 监控群组",()->chooseGroups());groups.setEnabled(false);add(root,groups);
        sizing=button("仓位设置",()->chooseSizing());sizing.setEnabled(false);add(root,sizing);
        LinearLayout nav=new LinearLayout(this);String[] labels={"持仓","信号","成交","日志","统计"};for(int j=0;j<labels.length;j++){final int k=j;nav.addView(button(labels[j],()->{page=k;render();}),new LinearLayout.LayoutParams(0,-2,1));}add(root,nav);
        ScrollView scroll=new ScrollView(this);content=vertical();scroll.addView(content);root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));render();if(endpoint.isEmpty())settings();
    }
    @Override protected void onStart(){super.onStart();visible=true;handler.removeCallbacks(poll);handler.post(poll);}
    @Override protected void onStop(){visible=false;handler.removeCallbacks(poll);super.onStop();}
    @Override protected void onDestroy(){worker.shutdownNow();handler.removeCallbacksAndMessages(null);super.onDestroy();}
    private void settings(){LinearLayout l=vertical();l.setPadding(dp(20),dp(12),dp(20),dp(8));EditText url=new EditText(this);url.setHint("https://你的服务器");url.setSingleLine(true);url.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);url.setText(endpoint);add(l,url);EditText secret=new EditText(this);secret.setHint("Dashboard Token（仅保存在内存）");secret.setSingleLine(true);secret.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);secret.setText(token);add(l,secret);
        AlertDialog d=new AlertDialog.Builder(this).setTitle("服务器连接").setView(l).setNegativeButton("取消",null).setPositiveButton("连接",null).create();d.setOnShowListener(v->d.getButton(-1).setOnClickListener(w->{String u=url.getText().toString().trim().replaceAll("/+$","");String t=secret.getText().toString().trim();try{URI uri=new URI(u);if(!"https".equals(uri.getScheme())||uri.getHost()==null||uri.getUserInfo()!=null||uri.getQuery()!=null||uri.getFragment()!=null||!uri.getPath().isEmpty()||t.length()<24)throw new Exception();}catch(Exception e){url.setError("请输入 HTTPS 服务器地址及有效 Token");return;}endpoint=u;token=t;generation++;eventStream="";lastEvent=0;state=null;connected=false;prefs.edit().putString("endpoint",u).apply();render();d.dismiss();fetch(null);}));d.show();}
    private void confirmPause(){if(state==null||busy||!connected)return;boolean paused=state.optBoolean("paused");new AlertDialog.Builder(this).setTitle(paused?"恢复新信号？":"暂停新开仓？").setMessage(paused?"仅接收之后的新信号。":"取消待开仓信号，已有仓位继续止盈止损。需要服务器正常运行。").setNegativeButton("取消",null).setPositiveButton("确定",(d,w)->fetch(paused?"resume":"pause")).show();}
    private void chooseGroups(){
        if(state==null||busy||!connected||!state.optBoolean("telegram_groups_ready"))return;
        JSONArray rows=state.optJSONArray("telegram_groups");if(rows==null||rows.length()==0){new AlertDialog.Builder(this).setTitle("暂无可用群组").setMessage("请先在服务器完成 Telegram 登录，并加入目标群。 ").setPositiveButton("关闭",null).show();return;}
        String[] names=new String[rows.length()];String[] ids=new String[rows.length()];boolean[] checked=new boolean[rows.length()];
        for(int i=0;i<rows.length();i++){JSONObject g=rows.optJSONObject(i);if(g==null)return;ids[i]=g.optString("id");names[i]=g.optString("name")+" · "+ids[i];checked[i]=g.optBoolean("selected");}
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle("选择 Telegram 监控群（最多20个）").setMultiChoiceItems(names,checked,(d,i,on)->checked[i]=on).setNegativeButton("取消",null).setPositiveButton("保存",null).create();
        dialog.setOnShowListener(v->dialog.getButton(-1).setOnClickListener(w->{JSONArray selected=new JSONArray();for(int i=0;i<ids.length;i++)if(checked[i])selected.put(ids[i]);if(selected.length()>20){Toast.makeText(this,"最多选择20个群",Toast.LENGTH_SHORT).show();return;}if(busy){Toast.makeText(this,"正在刷新，请重试",Toast.LENGTH_SHORT).show();return;}try{JSONObject body=new JSONObject();body.put("ids",selected);fetch("groups",body);dialog.dismiss();}catch(JSONException e){Toast.makeText(this,"请求生成失败",Toast.LENGTH_SHORT).show();}}));dialog.show();
    }
    private void chooseSizing(){
        if(!connected||busy||state==null)return;
        JSONObject current=state.optJSONObject("sizing");if(current==null)return;
        String[] modes={"risk","fixed","percent"};String[] titles={"按止损风险","固定保证金上限 (USDT)","余额比例上限 (%)"};
        LinearLayout l=vertical();l.setPadding(dp(20),dp(12),dp(20),dp(8));Spinner mode=new Spinner(this);mode.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,titles));
        int selected=0;for(int i=0;i<modes.length;i++)if(modes[i].equals(current.optString("mode")))selected=i;mode.setSelection(selected);add(l,mode);
        EditText value=new EditText(this);value.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL);value.setText(current.optString("value","0"));add(l,value);add(l,text("始终受止损风险及可用保证金限制，仅影响新开仓。比例输入大于0且不超过100的百分数（支持小数）。",13,MUTED));
        AlertDialog d=new AlertDialog.Builder(this).setTitle("模拟盘仓位设置").setView(l).setNegativeButton("取消",null).setPositiveButton("保存",null).create();
        d.setOnShowListener(v->d.getButton(-1).setOnClickListener(w->{if(busy||!connected){Toast.makeText(this,"正在刷新或未连接，请重试",Toast.LENGTH_SHORT).show();return;}String m=modes[mode.getSelectedItemPosition()];String x=m.equals("risk")?"0":value.getText().toString().trim();try{java.math.BigDecimal n=new java.math.BigDecimal(x);if(!m.equals("risk")&&(n.signum()<=0||(m.equals("percent")&&n.compareTo(new java.math.BigDecimal("100"))>0)||n.compareTo(new java.math.BigDecimal("100000000"))>0||n.scale()>6))throw new IllegalArgumentException();JSONObject body=new JSONObject().put("mode",m).put("value",x);fetch("sizing",body);d.dismiss();}catch(Exception e){value.setError("请输入有效金额或比例（最多6位小数）");}}));d.show();
    }
    private void confirmClose(JSONObject p){
        if(!connected||busy||p.optBoolean("stale"))return;final String id=p.optString("id");final int g=generation;
        new AlertDialog.Builder(this).setTitle("确认模拟全仓平仓？").setMessage(p.optString("symbol")+" · "+p.optString("side")+"。按服务器最新有效标记价模拟成交，计入滑点和手续费。").setNegativeButton("取消",null).setPositiveButton("平仓",(d,w)->{if(g!=generation||!connected||busy){Toast.makeText(this,"状态已变化，请重试",Toast.LENGTH_SHORT).show();return;}try{fetch("close",new JSONObject().put("id",id));}catch(JSONException e){Toast.makeText(this,"请求生成失败",Toast.LENGTH_SHORT).show();}}).show();
    }
    private void renderPerformance(){
        JSONObject p=state.optJSONObject("performance");if(p==null)return;JSONArray daily=p.optJSONArray("daily"),groups=p.optJSONArray("groups");
        if(daily!=null&&daily.length()>0){JSONObject last=daily.optJSONObject(daily.length()-1);if(last!=null)tile("今日已平仓净盈亏 · UTC+8",amount(val(last,"net_pnl"))+" USDT\n累计已平仓净盈亏 "+amount(val(last,"cumulative"))+" USDT（不含未实现盈亏）",GREEN);content.addView(new PnlChart(daily),new LinearLayout.LayoutParams(-1,dp(160)));}
        if(groups!=null)for(int i=0;i<groups.length();i++){JSONObject row=groups.optJSONObject(i);if(row!=null)tile("信号群 · "+val(row,"name"),"已平仓 "+row.optInt("closed")+" 笔 · 胜率 "+amount(val(row,"win_rate"))+"%\n净盈亏 "+amount(val(row,"net_pnl"))+" USDT",TEXT);}
    }
    private class PnlChart extends View{
        private final JSONArray rows;private final android.graphics.Paint paint=new android.graphics.Paint(3);
        PnlChart(JSONArray r){super(MainActivity.this);rows=r;setLayoutParams(new LinearLayout.LayoutParams(-1,dp(160)));setContentDescription("近30日累计已平仓净盈亏曲线");}
        @Override protected void onDraw(android.graphics.Canvas c){super.onDraw(c);int n=rows.length();if(n<2)return;double[] ys=new double[n];double lo=0,hi=0;for(int i=0;i<n;i++){JSONObject j=rows.optJSONObject(i);ys[i]=j==null?0:j.optDouble("cumulative",0);lo=Math.min(lo,ys[i]);hi=Math.max(hi,ys[i]);}if(hi==lo){hi+=1;lo-=1;}float left=dp(12),right=getWidth()-dp(12),top=dp(30),bottom=getHeight()-dp(25);paint.setColor(MUTED);paint.setTextSize(dp(12));c.drawText("近30日累计已平仓净盈亏 (USDT)",left,dp(17),paint);paint.setColor(0xff344454);paint.setStrokeWidth(dp(1));float zero=(float)(bottom-(0-lo)/(hi-lo)*(bottom-top));c.drawLine(left,zero,right,zero,paint);paint.setColor(GREEN);paint.setStrokeWidth(dp(2));for(int i=1;i<n;i++){float x0=left+(right-left)*(i-1)/(n-1),x1=left+(right-left)*i/(n-1);float y0=(float)(bottom-(ys[i-1]-lo)/(hi-lo)*(bottom-top)),y1=(float)(bottom-(ys[i]-lo)/(hi-lo)*(bottom-top));c.drawLine(x0,y0,x1,y1,paint);}paint.setColor(MUTED);c.drawText(rows.optJSONObject(0).optString("date"),left,getHeight()-dp(5),paint);String end=rows.optJSONObject(n-1).optString("date");c.drawText(end,right-paint.measureText(end),getHeight()-dp(5),paint);}
    }
    private boolean notificationsAllowed(){return android.os.Build.VERSION.SDK_INT<33||checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED;}
    private void enableNotifications(){if(android.os.Build.VERSION.SDK_INT>=33&&!notificationsAllowed())requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},71);else{Intent intent=new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,getPackageName());startActivity(intent);}}
    private void receiveEvents(JSONObject data){
        String stream=data.optString("event_stream","");long high=data.optLong("event_seq",0);if(stream.isEmpty())return;
        if(!stream.equals(eventStream)||high<lastEvent){eventStream=stream;lastEvent=high;return;}
        JSONArray events=data.optJSONArray("events");if(events==null)return;
        NotificationManager nm=getSystemService(NotificationManager.class);
        for(int i=0;i<events.length();i++){JSONObject e=events.optJSONObject(i);if(e==null)continue;long seq=e.optLong("seq");if(seq<=lastEvent)continue;lastEvent=seq;
            if(System.currentTimeMillis()/1000-e.optLong("time")>60||!notificationsAllowed()||!nm.areNotificationsEnabled())continue;
            String kind=e.optString("kind");String title=kind.equals("SIGNAL")?"收到交易信号":kind.equals("OPEN")?"模拟开仓":kind.equals("TP1")?"全仓止盈":kind.equals("SL")?"全仓止损":kind.equals("GUARD")?"自动风控暂停":kind.equals("RESET")?"新交易日":"模拟平仓";
            PendingIntent pi=PendingIntent.getActivity(this,0,new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
            Notification n=new Notification.Builder(this,"trades").setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle(title).setContentText(e.optString("message")).setStyle(new Notification.BigTextStyle().bigText(e.optString("message"))).setContentIntent(pi).setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).build();
            try{nm.notify("paper-trades",(int)(seq%2147483647),n);}catch(SecurityException ignored){}
        }
        lastEvent=Math.max(lastEvent,high);
    }
    private void fetch(String command){fetch(command,null);}
    private void fetch(String command,JSONObject body){if(busy||endpoint.isEmpty()||token.isEmpty()||worker.isShutdown()){if(command!=null)Toast.makeText(this,"正在刷新或未连接，请重试",Toast.LENGTH_SHORT).show();return;}busy=true;pause.setEnabled(false);groups.setEnabled(false);sizing.setEnabled(false);final String base=endpoint,key=token;final int g=generation;worker.execute(()->{JSONObject result=null;String err=null;HttpURLConnection c=null;try{URL url=new URL(base+"/api/"+(command==null?"state":command));c=(HttpURLConnection)url.openConnection();c.setInstanceFollowRedirects(false);c.setConnectTimeout(6000);c.setReadTimeout(6000);c.setRequestProperty("Authorization","Bearer "+key);c.setRequestMethod(command==null?"GET":"POST");if(body!=null){byte[] payload=body.toString().getBytes(StandardCharsets.UTF_8);c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");c.setFixedLengthStreamingMode(payload.length);try(OutputStream out=c.getOutputStream()){out.write(payload);}}int code=c.getResponseCode();if(code!=200)throw new IOException("HTTP "+code);try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){byte[] b=new byte[4096];int n;while((n=in.read(b))!=-1){out.write(b,0,n);if(out.size()>4000000)throw new IOException("响应过大");}result=new JSONObject(out.toString(StandardCharsets.UTF_8.name()));}}catch(Exception e){err=e.getClass().getSimpleName()+": "+e.getMessage();}finally{if(c!=null)c.disconnect();}final JSONObject data=result;final String error=err;handler.post(()->{busy=false;if(isDestroyed())return;if(g!=generation){if(visible)fetch(null);return;}if(data!=null){connected=true;state=data;if(visible)receiveEvents(data);render();}else{connected=false;sizing.setEnabled(false);status.setText("连接失败 · 数据可能已过期 · "+error);pause.setEnabled(false);groups.setEnabled(false);if(command!=null)Toast.makeText(this,"操作失败，请检查连接",Toast.LENGTH_LONG).show();}});});}
    private String amount(String s){try{return String.format(Locale.US,"%.2f",Double.parseDouble(s));}catch(Exception e){return s;}}
    private String val(JSONObject j,String k){return j.optString(k,"—");}
    private void tile(String heading,String body,int color){LinearLayout l=vertical();l.setBackground(rounded(CARD));l.setPadding(dp(14),dp(12),dp(14),dp(12));TextView t=text(heading,17,color);t.setTypeface(null,Typeface.BOLD);add(l,t);TextView b=text(body,14,MUTED);b.setPadding(0,dp(5),0,0);add(l,b);LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.bottomMargin=dp(10);content.addView(l,p);}
    private void render(){content.removeAllViews();if(state==null){sizing.setEnabled(false);status.setText("未连接 · 请配置服务器和 Token");account.setText("账户净值 — USDT");pause.setEnabled(false);groups.setEnabled(false);tile("等待连接","交易引擎在服务器运行。手机端不持有 Telegram 会话或交易所密钥。",MUTED);return;}
        JSONObject health=state.optJSONObject("health");status.setText((connected?"":"连接失效 · 数据可能已过期 | ")+"TG: "+(health==null?"—":health.optString("telegram"))+"  |  行情: "+(health==null?"—":health.optString("market"))+"  |  待入场 "+state.optInt("pending"));account.setText(amount(val(state,"equity"))+" USDT\n余额 "+amount(val(state,"balance")));pause.setText(state.optBoolean("paused")?"恢复开仓":"暂停开仓");pause.setEnabled(!busy&&connected);sizing.setEnabled(!busy&&connected&&state.optJSONObject("sizing")!=null);JSONArray groupRows=state.optJSONArray("telegram_groups");int selected=0;if(groupRows!=null)for(int i=0;i<groupRows.length();i++){JSONObject g=groupRows.optJSONObject(i);if(g!=null&&g.optBoolean("selected"))selected++;}groups.setText("Telegram 监控群组 · "+selected);groups.setEnabled(!busy&&connected&&state.optBoolean("telegram_groups_ready"));
        JSONObject guard=state.optJSONObject("guard");if(guard!=null){boolean locked=guard.optBoolean("locked");tile(locked?"自动风控锁定":"当日交易风控","已平仓净盈亏 "+amount(val(guard,"daily_net"))+" USDT / 亏损上限 "+val(guard,"daily_loss_limit")+" USDT\n连续亏损 "+guard.optInt("loss_streak")+" / "+guard.optInt("loss_streak_limit")+"\n"+(locked?guard.optString("reason")+"；已有仓位继续管理，UTC+8 次日解除":"UTC+8 自然日统计"),locked?RED:MUTED);}
        if(page==3){add(content,button("交易通知设置（仅前台接收）",()->enableNotifications()));JSONArray events=state.optJSONArray("events");if(events!=null){for(int i=events.length()-1;i>=Math.max(0,events.length()-30);i--){JSONObject e=events.optJSONObject(i);if(e!=null)tile("事件 #"+e.optLong("seq")+" · "+e.optString("kind"),new java.text.SimpleDateFormat("MM-dd HH:mm:ss",Locale.getDefault()).format(new java.util.Date(e.optLong("time")*1000))+"\n"+e.optString("message"),TEXT);}}}
        if(page==4){JSONObject stats=state.optJSONObject("statistics");if(stats==null){tile("暂无统计","请升级服务端。",MUTED);return;}tile("累计收益", "账户净值收益率 "+amount(val(stats,"net_return_pct"))+"%\n现金余额变化 "+amount(val(stats,"realized"))+" USDT\n已平仓手续费 "+amount(val(stats,"closed_fees"))+" USDT",GREEN);tile("已平仓交易", "总笔数 "+stats.optInt("closed")+" · 盈利 "+stats.optInt("wins")+" · 亏损 "+stats.optInt("losses")+" · 持平 "+stats.optInt("breakeven")+"\n胜率 "+(stats.isNull("win_rate")?"—":amount(val(stats,"win_rate"))+"%")+"\n利润因子 "+(stats.isNull("profit_factor")?"—":amount(val(stats,"profit_factor"))),TEXT);renderPerformance();tile("补收状态","补收超限次数 "+state.optInt("telegram_scan_gaps")+"\n漏收信号只记录，不自动追单。",MUTED);return;}
        String[] keys={"positions","signals","fills","logs"};JSONArray rows=state.optJSONArray(keys[page]);if(rows==null||rows.length()==0){tile("暂无记录","收到有效信号后自动更新。",MUTED);return;}
        for(int i=0;i<rows.length();i++){JSONObject j=rows.optJSONObject(i);if(j==null)continue;String symbol=val(j,"symbol"),side=val(j,"side");int color=side.equals("LONG")?GREEN:side.equals("SHORT")?RED:TEXT;
            if(page==0){tile(symbol+"  "+side,"杠杆 x"+val(j,"leverage")+" · "+val(j,"margin_mode")+"\n保证金 "+amount(val(j,"margin"))+" USDT\n入场 "+val(j,"entry")+"\n标记价 "+val(j,"mark")+(j.optBoolean("stale")?"（过期）":"")+"\n剩余数量 "+val(j,"remaining")+"\n止损 "+val(j,"sl")+"  全仓止盈 TP"+val(j,"tp_index")+"："+val(j,"tp")+"\n未实现盈亏 "+amount(val(j,"unrealized"))+" USDT",color);Button close=button("手动全仓平仓",()->confirmClose(j));close.setEnabled(connected&&!busy&&!j.optBoolean("stale")&&health!=null&&"已连接".equals(health.optString("market")));add(content,close);}
            else if(page==1)tile(symbol+"  "+side+"  "+val(j,"status"),"信号杠杆 x"+val(j,"signal_leverage")+" · "+val(j,"signal_margin_mode")+"\n原因："+val(j,"reason")+"\n全仓止盈 TP"+val(j,"tp_index")+"："+val(j,"tp")+"\n"+val(j,"text"),color);
            else if(page==2)tile(symbol+"  "+val(j,"reason"),"成交价 "+val(j,"price")+"\n数量 "+val(j,"qty")+"\n平仓净盈亏 "+amount(val(j,"net_pnl"))+" USDT（含双边手续费；旧版记录可能不全）",color);
            else tile(new java.text.SimpleDateFormat("MM-dd HH:mm:ss",Locale.getDefault()).format(new java.util.Date(j.optLong("time")*1000)),val(j,"message"),TEXT);
        }
    }
}
