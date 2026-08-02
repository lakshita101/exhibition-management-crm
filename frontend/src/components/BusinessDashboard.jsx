import { useEffect, useState } from 'react';
import axios from 'axios';
import {
  BadgeDollarSign, Banknote, CalendarCheck, CalendarClock, CheckCircle2, CircleDollarSign,
  CircleDotDashed, ClockAlert, HandCoins, RefreshCw, Repeat2, TicketCheck, UserCheck,
  Users, UserRoundCheck, XCircle,
} from 'lucide-react';
import './BusinessDashboard.css';

const API_URL = 'http://localhost:8000/api/dashboard/summary';
const emptyData = {
  sales: {}, customers: {}, exhibitions_summary: {}, financial: {}, tasks: {}, charts: {}, exhibitions: [],
};

const groups = [
  { key: 'sales', title: 'Sales summary', items: [
    ['total_leads', 'Total leads', Users], ['active_leads', 'Active leads', CircleDotDashed],
    ['new_leads', 'New leads', UserCheck], ['lost_leads', 'Lost leads', XCircle],
    ['converted_leads', 'Converted leads', CheckCircle2],
  ] },
  { key: 'customers', title: 'Customer summary', items: [
    ['total_clients', 'Total clients', Users], ['active_clients', 'Active clients', UserRoundCheck],
    ['new_clients', 'New clients', UserCheck], ['repeat_customers', 'Repeat customers', Repeat2],
  ] },
  { key: 'exhibitions_summary', title: 'Exhibition summary', items: [
    ['upcoming_exhibitions', 'Upcoming', CalendarClock], ['ongoing_exhibitions', 'Ongoing', TicketCheck],
    ['completed_exhibitions', 'Completed', CalendarCheck],
  ] },
  { key: 'financial', title: 'Financial summary', items: [
    ['total_revenue', 'Total revenue', Banknote, true], ['pending_payments', 'Pending payments', HandCoins, true],
    ['paid_invoices', 'Paid invoices', BadgeDollarSign], ['outstanding_amount', 'Outstanding', CircleDollarSign, true],
  ] },
  { key: 'tasks', title: 'Tasks', items: [
    ['todays_followups', "Today's follow-ups", CalendarCheck], ['meetings', 'Meetings', Users],
    ['pending_tasks', 'Pending tasks', CircleDotDashed], ['overdue_tasks', 'Overdue tasks', ClockAlert],
  ] },
];

const currency = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const number = new Intl.NumberFormat('en-US');

export default function BusinessDashboard() {
  const [filters, setFilters] = useState({ startDate: '', endDate: '', exhibition: 'all' });
  const [data, setData] = useState(emptyData);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const token = localStorage.getItem('token') || sessionStorage.getItem('token');
    const load = async () => {
      setLoading(true);
      try {
        const response = await axios.get(API_URL, {
          signal: controller.signal,
          headers: { Authorization: `Bearer ${token}` },
          params: { start_date: filters.startDate || undefined, end_date: filters.endDate || undefined, exhibition: filters.exhibition },
        });
        setData(response.data);
        setError('');
      } catch (requestError) {
        if (requestError.code !== 'ERR_CANCELED') setError(requestError.response?.data?.detail || 'Unable to load dashboard data.');
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    load();
    const timer = window.setInterval(load, 5 * 60 * 1000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [filters]);

  const refreshed = data.refreshed_at ? new Date(data.refreshed_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '';

  return <section className="business-dashboard" aria-busy={loading}>
    <div className="dashboard-toolbar">
      <div><p className="section-kicker">BUSINESS OVERVIEW</p><h2>Performance at a glance</h2></div>
      <span className="refresh-state"><RefreshCw size={14} className={loading ? 'spin' : ''} />{loading ? 'Updating…' : `Updated ${refreshed} · Auto-refreshes every 5 min`}</span>
    </div>
    <div className="dashboard-filters" aria-label="Dashboard filters">
      <label>From<input type="date" value={filters.startDate} max={filters.endDate || undefined} onChange={(event) => setFilters((value) => ({ ...value, startDate: event.target.value }))} /></label>
      <label>To<input type="date" value={filters.endDate} min={filters.startDate || undefined} onChange={(event) => setFilters((value) => ({ ...value, endDate: event.target.value }))} /></label>
      <label>Exhibition<select value={filters.exhibition} onChange={(event) => setFilters((value) => ({ ...value, exhibition: event.target.value }))}><option value="all">All exhibitions</option>{data.exhibitions.map((item) => <option key={item}>{item}</option>)}</select></label>
      {(filters.startDate || filters.endDate || filters.exhibition !== 'all') && <button onClick={() => setFilters({ startDate: '', endDate: '', exhibition: 'all' })}>Clear filters</button>}
      <span className="filter-scope">Date range and exhibition filters apply to every chart</span>
    </div>
    {error && <div className="dashboard-error" role="alert">{error}</div>}
    {!error && <>
      <div className="summary-groups">{groups.map((group) => <SummaryGroup key={group.key} group={group} values={data[group.key] || {}} />)}</div>
      <div className="charts-grid">
        <ChartCard title="Monthly sales" subtitle="Converted leads by month"><BarChart data={data.charts.monthly_sales || []} /></ChartCard>
        <ChartCard title="Revenue trend" subtitle="Collected revenue by month"><LineChart data={data.charts.revenue_trend || []} currencyValues /></ChartCard>
        <ChartCard title="Lead conversion funnel" subtitle="Pipeline movement"><FunnelChart data={data.charts.lead_conversion_funnel || []} /></ChartCard>
        <ChartCard title="Executive performance" subtitle="Assigned leads and conversions"><ExecutiveChart data={data.charts.executive_performance || []} /></ChartCard>
        <ChartCard title="Exhibition revenue" subtitle="Collected revenue by exhibition"><BarChart data={data.charts.exhibition_revenue || []} currencyValues /></ChartCard>
        <ChartCard title="Payment status" subtitle="Outstanding balance by status"><DonutChart data={data.charts.payment_status || []} /></ChartCard>
      </div>
    </>}
  </section>;
}

function SummaryGroup({ group, values }) {
  return <section className="summary-group"><h3>{group.title}</h3><div className="summary-cards">{group.items.map(([key, label, Icon, isCurrency]) => <article className="summary-card" key={key}><span className="summary-icon"><Icon size={17} /></span><div><p>{label}</p><strong>{isCurrency ? currency.format(values[key] || 0) : number.format(values[key] || 0)}</strong></div></article>)}</div></section>;
}

function ChartCard({ title, subtitle, children }) {
  return <article className="chart-card"><div className="chart-heading"><div><h3>{title}</h3><p>{subtitle}</p></div><span>LIVE</span></div>{children}</article>;
}

function EmptyChart() { return <div className="empty-chart">No data for this selection</div>; }

function BarChart({ data, currencyValues = false }) {
  if (!data.length) return <EmptyChart />;
  const max = Math.max(...data.map((item) => item.value), 1);
  return <div className="vertical-chart">{data.slice(-7).map((item) => <div className="vertical-item" key={item.label}><span className="bar-number">{currencyValues ? currency.format(item.value) : number.format(item.value)}</span><div className="vertical-track"><span style={{ height: `${Math.max((item.value / max) * 100, 2)}%` }} /></div><small title={item.label}>{formatLabel(item.label)}</small></div>)}</div>;
}

function LineChart({ data, currencyValues = false }) {
  if (!data.length) return <EmptyChart />;
  const max = Math.max(...data.map((item) => item.value), 1);
  const points = data.slice(-8).map((item, index, values) => `${(index / Math.max(values.length - 1, 1)) * 100},${92 - (item.value / max) * 76}`).join(' ');
  return <div className="line-chart"><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="Revenue trend chart"><polyline points={points} /></svg><div className="line-labels">{data.slice(-8).map((item) => <small key={item.label} title={`${item.label}: ${currencyValues ? currency.format(item.value) : item.value}`}>{formatLabel(item.label)}</small>)}</div></div>;
}

function FunnelChart({ data }) {
  if (!data.length) return <EmptyChart />;
  const max = Math.max(...data.map((item) => item.value), 1);
  return <div className="funnel">{data.map((item, index) => <div key={item.label} style={{ width: `${Math.max(42, (item.value / max) * 100)}%`, background: ['#2563eb', '#7c3aed', '#059669', '#dc2626'][index] }}><span>{item.label}</span><strong>{item.value}</strong></div>)}</div>;
}

function ExecutiveChart({ data }) {
  if (!data.length) return <EmptyChart />;
  const max = Math.max(...data.map((item) => item.value), 1);
  return <div className="horizontal-chart">{data.slice(0, 6).map((item) => <div className="horizontal-row" key={item.label}><span title={item.label}>{item.label}</span><div><i style={{ width: `${(item.value / max) * 100}%` }} /><b style={{ width: `${(item.converted / max) * 100}%` }} /></div><strong>{item.converted}/{item.value}</strong></div>)}</div>;
}

function DonutChart({ data }) {
  if (!data.length || !data.some((item) => item.value)) return <EmptyChart />;
  const total = data.reduce((sum, item) => sum + item.value, 0);
  const colors = ['#16a34a', '#f59e0b', '#dc2626', '#2563eb'];
  const gradient = data.map((item, index) => {
    const start = data.slice(0, index).reduce((sum, entry) => sum + (entry.value / total) * 100, 0);
    const end = start + (item.value / total) * 100;
    return `${colors[index % colors.length]} ${start}% ${end}%`;
  }).join(', ');
  return <div className="donut-wrap"><div className="donut" style={{ background: `conic-gradient(${gradient})` }}><span>{currency.format(total)}<small>invoice value</small></span></div><div className="donut-legend">{data.map((item, index) => <p key={item.label}><i style={{ background: colors[index % colors.length] }} />{item.label}<strong>{currency.format(item.value)}</strong></p>)}</div></div>;
}

function formatLabel(label) {
  if (/^\d{4}-\d{2}$/.test(label)) return new Date(`${label}-01T00:00:00`).toLocaleDateString([], { month: 'short' });
  return label.length > 12 ? `${label.slice(0, 11)}…` : label;
}
