package cn.stockassistant.pro;

/** Research triage only. Not calibrated probability, predicted return or AI.
 * All inputs refer to previous close or validated next-session auction.
 * No live trade authorization is possible from this class.
 */
public final class LeaderResearch {
    public static final class Result {
        public final int available,total,matched;
        public final boolean cohort;
        public final String explanation;
        Result(int a,int t,int m,boolean c,String e){available=a;total=t;matched=m;cohort=c;explanation=e;}
    }
    private static boolean finite(double x){return !Double.isNaN(x)&&!Double.isInfinite(x);}
    static int minute(String s){
        if(s==null||!s.matches("[0-9]{2}:[0-9]{2}:[0-9]{2}"))return -1;
        int h=Integer.parseInt(s.substring(0,2)),m=Integer.parseInt(s.substring(3,5)),z=Integer.parseInt(s.substring(6,8));
        if(h>23||m>59||z>59)return -1;
        int t=h*60+m;
        return ((t>=565&&t<=690)||(t>=780&&t<=900))?t:-1;
    }
    public static Result assess(double gap,String first,double breaks,int peerCount){
        int a=0,m=0;StringBuilder e=new StringBuilder();
        boolean low=finite(gap)&&gap>=0&&gap<=3;
        if(finite(gap)){a++;if(low)m++;e.append(low?"低溢价匹配；":"不属于低溢价组；");}else e.append("竞价缺失；");
        int t=minute(first);boolean late=t>=780;
        if(t>=0){a++;if(late)m++;e.append(late?"下午封板匹配；":"非下午封板；");}else e.append("封板时间缺失或无效；");
        if(finite(breaks)&&breaks>=0&&breaks==Math.floor(breaks)){a++;e.append("炸板 "+(long)breaks+"次；");}else e.append("炸板数据缺失；");
        if(peerCount>=0){a++;e.append("前日同行业其他涨停 "+peerCount+"只；");}else e.append("行业信息缺失；");
        // Peer count and break count are descriptive, not validated scoring factors.
        e.append("盘中承接未验证；不产生买卖信号");
        return new Result(a,5,m,low&&late,e.toString());
    }
    private LeaderResearch(){}
}
