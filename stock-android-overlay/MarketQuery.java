package cn.stockassistant.pro;
public final class MarketQuery {
    private MarketQuery(){}
    public static String path(String endpoint,String day,boolean latest){
        if(!"limit_up".equals(endpoint)&&!"lianban".equals(endpoint))throw new IllegalArgumentException("endpoint");
        if(day==null||!day.matches("[0-9]{8}"))throw new IllegalArgumentException("date");
        return endpoint+(latest?"":"?date="+day);
    }
    public static boolean accept(String requested,String actual,boolean latest){
        if(requested==null||actual==null||!requested.matches("[0-9]{8}")||!actual.matches("[0-9]{8}"))return false;
        return latest?actual.compareTo(requested)<=0:actual.equals(requested);
    }
}
