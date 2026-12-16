package cn.stockassistant.pro;
public final class LeaderResearchTest {
    static void require(boolean x){if(!x)throw new AssertionError();}
    public static void main(String[] args){
        LeaderResearch.Result r=LeaderResearch.assess(2.1,"14:03:00",1,4);
        require(r.cohort&&r.matched==2&&r.available==4&&r.total==5);
        require(!LeaderResearch.assess(3.01,"14:03:00",1,4).cohort);
        require(!LeaderResearch.assess(2,"09:35:00",0,0).cohort);
        require(LeaderResearch.assess(Double.NaN,null,Double.NaN,-1).available==0);
        require(LeaderResearch.assess(0,"13:00:00",0,0).cohort);
        require(LeaderResearch.assess(3,"15:00:00",0,0).cohort);
        require(LeaderResearch.minute("12:30:00")==-1);
        require(LeaderResearch.minute("14:61:00")==-1);
        require(LeaderResearch.minute("14:30:60")==-1);
        require(LeaderResearch.assess(2,"14:03:00",-1,-1).available==2);
        System.out.println("10 leader research checks passed");
    }
}
