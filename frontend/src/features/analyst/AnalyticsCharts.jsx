import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { formatCount, formatDuration } from './analyticsFormat.js';

const tick = { fill: '#53665d', fontSize: 12 };
const tooltipStyle = { border: '1px solid #dce5df', borderRadius: 8, fontSize: 13, boxShadow: '0 5px 18px #11292116' };

export function DistributionChart({ id, title, distribution, field, missingLabel, color, sampleSize }) {
  const rows = distribution.map((row) => ({ name: row[field] ?? missingLabel, count: row.count }));
  return (
    <figure className="surface surface-body chart-card" aria-labelledby={id}>
      <figcaption className="chart-heading"><h2 id={id}>{title}</h2><span>{formatCount(sampleSize)} tickets</span></figcaption>
      {rows.length === 0 ? <p className="chart-empty">No tickets in this period.</p> : <>
        <div className="distribution-scroll" tabIndex={0} role="region" aria-label={title}>
          <ResponsiveContainer width="100%" height={Math.max(170, rows.length * 32 + 30)}>
            <BarChart accessibilityLayer layout="vertical" data={rows} margin={{ left: 0, right: 16, top: 8, bottom: 3 }}>
              <CartesianGrid stroke="#e6ede8" horizontal={false} />
              <XAxis type="number" allowDecimals={false} tick={tick} axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="name" width={112} tick={tick} axisLine={false} tickLine={false}
                tickFormatter={(value) => value.length > 15 ? `${value.slice(0, 14)}…` : value} />
              <Tooltip isAnimationActive={false} contentStyle={tooltipStyle} formatter={(value) => [formatCount(value), 'Tickets']} />
              <Bar dataKey="count" fill={color} radius={[0, 5, 5, 0]} maxBarSize={19} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <ul className="sr-only">{rows.map(({ name, count }, index) => <li key={index}>{name}, {formatCount(count)} tickets</li>)}</ul>
      </>}
    </figure>
  );
}

export function ResolutionChart({ manual, aiAssisted }) {
  const canCompare = Number.isFinite(manual.meanSeconds) && Number.isFinite(aiAssisted.meanSeconds);
  const points = canCompare ? [
    { mode: 'Manual', seconds: manual.meanSeconds, sample: manual.sampleSize },
    { mode: 'AI-assisted', seconds: aiAssisted.meanSeconds, sample: aiAssisted.sampleSize },
  ] : [];
  return (
    <figure className="surface surface-body chart-card" aria-labelledby="resolution-chart-title">
      <figcaption className="chart-heading"><h2 id="resolution-chart-title">Resolution time comparison</h2><span>Minutes</span></figcaption>
      {canCompare ? <>
        <ResponsiveContainer width="100%" height={245}>
          <BarChart accessibilityLayer data={points.map((point) => ({ ...point, minutes: point.seconds / 60 }))}
            margin={{ left: 0, right: 16, top: 12, bottom: 3 }}>
            <CartesianGrid stroke="#e6ede8" vertical={false} />
            <XAxis dataKey="mode" tick={tick} axisLine={false} tickLine={false} />
            <YAxis width={57} tick={tick} axisLine={false} tickLine={false} />
            <Tooltip contentStyle={tooltipStyle} isAnimationActive={false}
              formatter={(value, _name, item) => [formatDuration(value * 60), Number.isFinite(item?.payload?.sample)
                ? `Mean · ${formatCount(item.payload.sample)} tickets` : 'Mean']} />
            <Bar dataKey="minutes" fill="#176c57" radius={[6, 6, 0, 0]} maxBarSize={82} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
        <ul className="sr-only">{points.map((point) => <li key={point.mode}>
          {point.mode}, {formatDuration(point.seconds)} across {formatCount(point.sample)} resolved tickets
        </li>)}</ul>
      </> : <div className="chart-empty"><strong>Insufficient data for a comparison</strong>
        <p>Both manual and AI-assisted groups need resolved tickets in this period.</p></div>}
    </figure>
  );
}
