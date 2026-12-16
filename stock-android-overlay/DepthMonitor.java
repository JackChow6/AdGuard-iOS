package cn.stockassistant.pro;

/** Same-session snapshot comparisons, never a measure of executed flow. */
public final class DepthMonitor {
    public static int session(int t){
        if(t>=34200&&t<=41400)return 1;
        if(t>=46800&&t<=54000)return 2;
        return 0;
    }
    public static final class Snapshot {
        public final int time;
        public final double price,bids,asks;
        public Snapshot(int t,double p,double b,double a){
            if(session(t)==0||!DepthResearch.finite(p)||p<=0||!DepthResearch.finite(b)||!DepthResearch.finite(a)||b<0||a<0||!DepthResearch.finite(b+a))throw new IllegalArgumentException("snapshot");
            time=t;price=p;bids=b;asks=a;
        }
        public double share(){return bids+asks>0?100*bids/(bids+asks):Double.NaN;}
    }
    public static final class Change {
        public final String state;
        public final double pricePct,bidDelta,askDelta,shareDelta;
        Change(String state,double p,double b,double a,double s){this.state=state;pricePct=p;bidDelta=b;askDelta=a;shareDelta=s;}
    }
    private Snapshot last;
    private String day="";
    public void reset(){last=null;day="";}
    private Change only(String s){return new Change(s,Double.NaN,Double.NaN,Double.NaN,Double.NaN);}
    public Change accept(String date,int now,Snapshot s){
        // Clock comparison is a plausibility check, not proof of quote date.
        if(!date.equals(day)){reset();day=date;}
        if(session(now)==0||session(now)!=session(s.time)||now-s.time>120||s.time-now>5){last=null;return only("CLOCK_UNVERIFIED");}
        if(last==null||session(last.time)!=session(s.time)||s.time-last.time>120){last=s;return only("BASELINE");}
        if(s.time==last.time)return only("DUPLICATE_TIME");
        if(s.time<last.time){last=null;return only("TIME_REVERSED");}
        Change x=new Change("COMPARABLE",100*(s.price/last.price-1),s.bids-last.bids,s.asks-last.asks,s.share()-last.share());
        last=s;return x;
    }
}
