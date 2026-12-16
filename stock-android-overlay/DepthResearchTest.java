package cn.stockassistant.pro;
public final class DepthResearchTest {
    static void ok(boolean x){if(!x)throw new AssertionError();}
    static void rejects(Runnable r){try{r.run();throw new AssertionError("accepted invalid input");}catch(IllegalArgumentException expected){}}
    public static void main(String[] args){
        double[] bp={10,9.99,9.98,9.97,9.96},ap={10.01,10.02,10.03,10.04,10.05},b={20,20,20,20,20},a={10,10,10,10,10};
        DepthResearch.Book x=DepthResearch.book(bp,b,ap,a);
        ok(Math.abs(x.buyShare-66.6666666667)<1e-8);
        ok(Math.abs(x.spread-.01)<1e-8);
        double[] zero=new double[5];
        ok(Double.isNaN(DepthResearch.book(zero,zero,zero,zero).buyShare));
        ok(DepthResearch.book(bp,b,zero,zero).buyShare==100);
        rejects(()->DepthResearch.book(ap,b,bp,a));
        rejects(()->DepthResearch.book(bp,new double[]{20,0,1,1,1},ap,a));
        ok(DepthResearch.second("15:02:11.166")==54131);
        ok(DepthResearch.second("09:61:00")==-1);
        DepthResearch.Tape t=new DepthResearch.Tape();
        t.add("09:25:00",10,10,2);t.add("09:30:00",10,20,1);t.add("09:30:00",10,10,0);t.add("09:30:01",10,5,9);
        ok(t.rows==4&&t.neutral==1&&t.unknown==1);
        ok(Math.abs(t.buyShare()-66.6666666667)<1e-8);
        ok(Math.abs(t.directionalCoverage()-66.6666666667)<1e-8);
        rejects(()->t.add("09:29:59",10,1,1));
        rejects(()->t.add("09:31:00",10,-1,0));
        ok(Double.isNaN(new DepthResearch.Tape().buyShare()));
        System.out.println("14 depth research checks passed");
    }
}
