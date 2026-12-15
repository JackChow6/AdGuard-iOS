package cn.stockassistant.pro;

import android.app.Activity;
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
    private EditText key,date;
    private TextView output,status;
    private Button refresh;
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
        TextView title=new TextView(this);title.setText("龙头观察 V1.1.1");title.setTextSize(24);root.addView(title);
        TextView disclaimer=new TextView(this);
        disclaimer.setText("只读研究工具 · 非交易信号\n历史涨停池为收盘数据；当日盘中快照可能变化。");
        root.addView(disclaimer);
        key=new EditText(this);key.setHint("KLineAPI 密钥（本次使用）");
        key.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setSaveEnabled(false);root.addView(key);
        date=new EditText(this);date.setHint("交易日期 YYYYMMDD");date.setSingleLine(true);
        date.setInputType(InputType.TYPE_CLASS_NUMBER);
        SimpleDateFormat fmt=new SimpleDateFormat("yyyyMMdd",Locale.US);
        fmt.setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));date.setText(fmt.format(new Date()));root.addView(date);
        refresh=new Button(this);refresh.setText("查询涨停池 / 连板天梯");root.addView(refresh);
        auto=new CheckBox(this);auto.setText("交易时段每60秒刷新（仅前台）");auto.setSaveEnabled(false);root.addView(auto);
        status=new TextView(this);root.addView(status);
        auto.setOnCheckedChangeListener((button,checked)->{ui.removeCallbacks(tick);if(checked&&foreground)ui.post(tick);});
        ScrollView scroll=new ScrollView(this);output=new TextView(this);
        output.setTextSize(15);output.setTextIsSelectable(true);scroll.addView(output);
        root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(root);
        refresh.setOnClickListener(v->load());
    }
    private void load() {
        if(busy||destroyed||!foreground)return;
        final String token=key.getText().toString().trim(), day=date.getText().toString().trim();
        if(token.isEmpty()||!validDate(day)){status.setText("请输入密钥及有效日期");return;}
        busy=true;refresh.setEnabled(false);output.setText("");status.setText("查询中…");
        worker.execute(()->{
            String result;
            try{
                JSONObject pool=request("limit_up",day,token);
                JSONObject ladder=request("lianban",day,token);
                result=render(pool,ladder,day);
            }catch(Exception ex){result="查询失败："+(ex instanceof IOException?ex.getMessage():"响应格式或日期校验失败");}
            final String msg=result, received=requestClock();
            ui.post(()->{if(!destroyed){busy=false;refresh.setEnabled(true);if(foreground&&day.equals(date.getText().toString().trim())&&token.equals(key.getText().toString().trim())){output.setText(msg);status.setText("请求结束："+received+"；非行情更新时间");}else{output.setText("");status.setText("查询条件或页面状态已改变，请重新刷新");}}});
        });
    }
    static boolean validDate(String d){
        if(!d.matches("[0-9]{8}"))return false;
        try{SimpleDateFormat f=new SimpleDateFormat("yyyyMMdd",Locale.US);f.setLenient(false);return d.equals(f.format(f.parse(d)));}catch(Exception e){return false;}
    }
    private static JSONObject request(String endpoint,String day,String token)throws Exception{
        URL url=new URL("https://klineapi.com/v1/"+endpoint+"?date="+day);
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
    @Override protected void onStop(){foreground=false;ui.removeCallbacks(tick);super.onStop();}
    @Override protected void onDestroy(){destroyed=true;worker.shutdownNow();ui.removeCallbacksAndMessages(null);super.onDestroy();}
}
