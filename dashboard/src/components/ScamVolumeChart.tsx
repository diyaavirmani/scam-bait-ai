import { AreaChart, Area, CartesianGrid, ResponsiveContainer, YAxis, XAxis, Tooltip } from 'recharts';

export interface ChartPoint { name: string; messages: number; }

export const ScamVolumeChart = ({ data }: { data: ChartPoint[] }) => {
  const total = data.reduce((sum, point) => sum + point.messages, 0);
  const tick = { fontSize: 11, fill: '#475569' };
  return (
    <figure>
      <figcaption className="text-[13px] text-slate-600 mb-2">
        Incoming messages per minute, all cases · Last 60 minutes (IST)
        {!!total && <span className="sr-only">, {total} shown</span>}
      </figcaption>
      <div className="relative">
        <ResponsiveContainer width="100%" height={166}>
          <AreaChart data={data} margin={{ top: 10, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="#dce4ec" strokeDasharray="3 4" />
            <XAxis dataKey="name" tick={tick} tickLine={false} axisLine={false} tickMargin={8} minTickGap={27} interval="preserveStartEnd" />
            <YAxis allowDecimals={false} tick={tick} axisLine={false} tickLine={false} width={26} />
            <Tooltip isAnimationActive={false} labelFormatter={time => time + ' IST'} />
            <Area type="linear" dataKey="messages" stroke="#0f766e" strokeWidth={2} fill="#ccfbf1" fillOpacity={0.8} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
        {!total && <p className="absolute inset-0 pointer-events-none grid place-items-center">
          <span className="px-3 py-1 bg-white text-sm text-slate-600">No messages in the last hour</span>
        </p>}
      </div>
    </figure>
  );
};
