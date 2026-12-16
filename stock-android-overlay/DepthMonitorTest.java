package cn.stockassistant.pro;
public final class DepthMonitorTest{
    static void ok(boolean b){if(!b)throw new AssertionError();}
    static DepthMonitor.Snapshot s(int t,double p,double b,double a){return new DepthMonitor.Snapshot(t,p,b,a);}
    public static void main(String[] args){
        DepthMonitor m=new DepthMonitor();String d="20261216";
        ok(m.accept(d,34210,s(34200,10,100,100)).state.equals("BASELINE"));
        DepthMonitor.Change c=m.accept(d,34240,s(34230,10.1,120,80));
        ok(c.state.equals("COMPARABLE")&&Math.abs(c.pricePct-1)<1e-8&&c.bidDelta==20&&c.askDelta==-20&&c.shareDelta==10);
        ok(m.accept(d,34250,s(34230,10.1,130,80)).state.equals("DUPLICATE_TIME"));
        ok(m.accept(d,34250,s(34229,10,100,100)).state.equals("TIME_REVERSED"));
        ok(m.accept(d,34250,s(34240,10,100,100)).state.equals("BASELINE"));
        ok(m.accept(d,34480,s(34240,10,100,100)).state.equals("CLOCK_UNVERIFIED"));
        ok(m.accept(d,46801,s(46800,10,100,100)).state.equals("BASELINE"));
        ok(m.accept("20261217",46831,s(46830,10,100,100)).state.equals("BASELINE"));
        ok(m.accept("20261217",46831,s(46840,10,100,100)).state.equals("CLOCK_UNVERIFIED"));
        m.reset();ok(m.accept(d,34201,s(34200,10,0,0)).state.equals("BASELINE"));
        ok(Double.isNaN(m.accept(d,34231,s(34230,10,100,100)).shareDelta));
        ok(DepthMonitor.session(43200)==0);
        System.out.println("12 depth monitor checks passed");
    }
}
