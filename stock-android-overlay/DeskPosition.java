package cn.stockassistant.pro;

import java.util.Locale;
public final class DeskPosition {
    public final String code;
    public final int shares,sellable;
    public final double cost;
    public DeskPosition(String c,int q,int s,double p){
        if(c==null||!c.matches("(60|00)[0-9]{4}")||q<=0||q>10000000||s<0||s>q||!Double.isFinite(p)||p<=0||p>100000)throw new IllegalArgumentException("position");
        code=c;shares=q;sellable=s;cost=p;
    }
    public double profit(double price){if(!Double.isFinite(price)||price<=0)throw new IllegalArgumentException("price");return (price-cost)*shares;}
    public int tQuantity(){return Math.min(sellable,shares/2)/100*100;}
    public double breakEven(double buy,int q){
        if(!Double.isFinite(buy)||buy<=0||q<=0||q%100!=0||q>sellable)throw new IllegalArgumentException("quantity");
        double debit=buy*q+Math.max(5,buy*q*.0003)+buy*q*.00001;
        double lo=buy,hi=buy+100;
        for(int i=0;i<70;i++){double p=(lo+hi)/2,v=p*q;double proceeds=v-Math.max(5,v*.0003)-v*.00051;if(proceeds<debit)lo=p;else hi=p;}
        return Math.ceil(hi*100)/100;
    }
}
