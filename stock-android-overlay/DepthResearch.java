package cn.stockassistant.pro;

/** Descriptive microstructure metrics; not trading signals. */
public final class DepthResearch {
    public static boolean finite(double x){return !Double.isNaN(x)&&!Double.isInfinite(x);}
    public static int second(String s){
        if(s==null||!s.matches("[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]{1,9})?"))return -1;
        int h=Integer.parseInt(s.substring(0,2)),m=Integer.parseInt(s.substring(3,5)),z=Integer.parseInt(s.substring(6,8));
        return h<24&&m<60&&z<60?h*3600+m*60+z:-1;
    }
    public static final class Book {
        public final double bids,asks,buyShare,spread;
        Book(double b,double a,double f,double s){bids=b;asks=a;buyShare=f;spread=s;}
    }
    private static double depth(double[] prices,double[] sizes,boolean bid){
        if(prices.length!=5||sizes.length!=5)throw new IllegalArgumentException("levels");
        double sum=0,last=0;boolean empty=false;
        for(int i=0;i<5;i++){
            double p=prices[i],q=sizes[i];
            if(!finite(p)||!finite(q)||p<0||q<0||(p==0)!=(q==0))throw new IllegalArgumentException("invalid level");
            if(p==0){empty=true;continue;}
            if(empty||i>0&&(bid?p>=last:p<=last))throw new IllegalArgumentException("level order");
            sum+=q;last=p;
        }
        if(!finite(sum))throw new IllegalArgumentException("overflow");
        return sum;
    }
    public static Book book(double[] bp,double[] bv,double[] ap,double[] av){
        double b=depth(bp,bv,true),a=depth(ap,av,false);
        if(b>0&&a>0&&bp[0]>=ap[0])throw new IllegalArgumentException("crossed or locked book");
        double total=b+a;
        return new Book(b,a,total>0&&finite(total)?100*(b/total):Double.NaN,b>0&&a>0?ap[0]-bp[0]:Double.NaN);
    }
    public static final class Tape {
        public int rows,neutral,after,unknown;
        public double buyLots,sellLots,neutralLots,afterLots,unknownLots,buyValue,sellValue;
        private int last=-1;
        public void add(String time,double price,double lots,int side){
            int t=second(time);
            if(t<0||t<last||!finite(price)||!finite(lots)||price<=0||lots<=0||!finite(price*lots*100))throw new IllegalArgumentException("invalid trade");
            last=t;rows++;
            if(side==1){buyLots+=lots;buyValue+=price*lots*100;}
            else if(side==0){sellLots+=lots;sellValue+=price*lots*100;}
            else if(side==2){neutral++;neutralLots+=lots;}
            else if(side==5){after++;afterLots+=lots;}
            else{unknown++;unknownLots+=lots;}
            if(!finite(buyLots+sellLots+neutralLots+afterLots+unknownLots)||!finite(buyValue+sellValue))throw new IllegalArgumentException("overflow");
        }
        public double buyShare(){double d=buyValue+sellValue;return d>0?100*(buyValue/d):Double.NaN;}
        public double directionalCoverage(){double d=buyLots+sellLots+neutralLots+afterLots+unknownLots;return d>0?100*((buyLots+sellLots)/d):Double.NaN;}
    }
    private DepthResearch(){}
}
