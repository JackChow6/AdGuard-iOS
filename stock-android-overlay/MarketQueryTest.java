package cn.stockassistant.pro;
public final class MarketQueryTest {
    static void ok(boolean b){if(!b)throw new AssertionError();}
    public static void main(String[] args){
        ok(MarketQuery.path("limit_up","20261216",true).equals("limit_up"));
        ok(MarketQuery.path("lianban","20261215",false).equals("lianban?date=20261215"));
        ok(MarketQuery.accept("20261216","20261215",true));
        ok(!MarketQuery.accept("20261216","20261217",true));
        ok(!MarketQuery.accept("20261216","20261215",false));
        ok(MarketQuery.accept("20261216","20261216",false));
        ok(!MarketQuery.accept("20261216","bad",true));
        try{MarketQuery.path("wrong","20261216",true);throw new AssertionError();}catch(IllegalArgumentException expected){}
        System.out.println("8 market query checks passed");
    }
}
