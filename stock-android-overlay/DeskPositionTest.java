package cn.stockassistant.pro;
public final class DeskPositionTest {
    static void ok(boolean v){if(!v)throw new AssertionError();}
    public static void main(String[] args){
        DeskPosition p=new DeskPosition("000001",500,300,10);
        ok(p.tQuantity()==200);ok(Math.abs(p.profit(10.5)-250)<1e-8);
        ok(p.breakEven(10,100)==10.11);
        ok(new DeskPosition("600519",100,0,100).tQuantity()==0);
        try{new DeskPosition("000001",100,200,10);throw new AssertionError();}catch(IllegalArgumentException expected){}
        try{p.breakEven(10,400);throw new AssertionError();}catch(IllegalArgumentException expected){}
        System.out.println("6 desk position checks passed");
    }
}
