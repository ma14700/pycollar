const DKX_PERIOD=20;
const MADKX_PERIOD=10;
const WEIGHT_SUM=DKX_PERIOD*(DKX_PERIOD+1)/2;

// Match the strategy indicator. OHLC arrays use the chart's [open, close, low, high] order.
export function calculateDkx(bars) {
    const mid=bars.map(([open,close,low,high])=>(3*close+low+open+high)/6);
    const dkx=mid.map((_,index)=>{
        if (index+1<DKX_PERIOD) return null;
        let weighted=0;
        for (let weight=1;weight<=DKX_PERIOD;weight++) {
            weighted+=mid[index-DKX_PERIOD+weight]*weight;
        }
        return weighted/WEIGHT_SUM;
    });
    const madkx=dkx.map((_,index)=>{
        if (index+1<DKX_PERIOD+MADKX_PERIOD-1) return null;
        return dkx.slice(index-MADKX_PERIOD+1,index+1).reduce((sum,value)=>sum+value,0)/MADKX_PERIOD;
    });
    return {dkx,madkx};
}
