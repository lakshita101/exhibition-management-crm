import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';

const groups = {
  sales: 'Sales KPIs', leads: 'Lead KPIs', customers: 'Customer KPIs',
  exhibitions: 'Exhibition KPIs', finance: 'Financial KPIs', operations: 'Operational KPIs',
  design: 'Design workflow KPIs',
};

const labels = {
  total_revenue: 'Total revenue', period_sales: 'Sales in period', average_deal_value: 'Average deal value', sales_conversion_rate: 'Sales conversion rate', target_achievement: 'Target achievement', sales_growth: 'Sales growth',
  total: 'Total', qualified: 'Qualified', lost: 'Lost', converted: 'Converted', average_response_time_hours: 'Average response time', average_conversion_time_days: 'Average conversion time',
  active: 'Active', repeat: 'Repeat customers', retention_rate: 'Retention rate', satisfaction_score: 'Satisfaction score', upcoming: 'Upcoming', total_booths: 'Total booths', occupancy_rate: 'Occupancy rate', booth_revenue: 'Booth revenue',
  outstanding_payments: 'Outstanding payments', payments_received: 'Payments received', overdue_payments: 'Overdue payments', gst_collected: 'GST collected', profit_margin: 'Profit margin',
  completed_tasks: 'Completed tasks', pending_tasks: 'Pending tasks', employee_productivity: 'Employee productivity', average_follow_up_time_hours: 'Average follow-up time', average_resolution_time_hours: 'Average resolution time',
  total_requests: 'Total requests', new_requests: 'New requests', in_progress_requests: 'In progress', client_review_requests: 'Client review', revision_requests: 'Revisions', approved_requests: 'Approved', overdue_requests: 'Overdue', due_today_requests: 'Due today', completed_design_tasks: 'Completed design tasks', pending_design_tasks: 'Pending design tasks',
};

const percentKeys = new Set(['sales_conversion_rate', 'target_achievement', 'sales_growth', 'retention_rate', 'occupancy_rate', 'profit_margin', 'employee_productivity']);
const currencyKeys = new Set(['total_revenue', 'average_deal_value', 'booth_revenue', 'outstanding_payments', 'payments_received', 'overdue_payments', 'gst_collected']);

function valueOf(key, value) {
  if (value == null) return 'Not available';
  if (currencyKeys.has(key)) return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value);
  if (percentKeys.has(key)) return `${value}%`;
  if (key.endsWith('_hours')) return `${value} h`;
  if (key.endsWith('_days')) return `${value} d`;
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(value);
}

const breakdownTone=(metric,value)=>{
  if(['lost','overdue','revisions'].includes(metric))return value>0?'danger':'good';
  if(['pending','review','outstanding'].includes(metric))return value>0?'warning':'neutral';
  if(['conversion_rate','retention_rate','occupancy_rate','productivity'].includes(metric))return value>=75?'good':value>=40?'warning':'danger';
  if(['converted','revenue','sales','received','completed','approved'].includes(metric))return Number(value)>0?'good':'neutral';
  return 'neutral';
};

function breakdownValue(column, value) {
  if (value == null) return '—';
  if (column.format === 'currency') return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value);
  if (column.format === 'percent') return `${value}%`;
  if (column.format === 'number') return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(value);
  return String(value);
}

function KpiBreakdown({ definition }) {
  if (!definition) return null;
  return <div className="kpi-breakdown"><div className="kpi-breakdown-heading">{definition.title}</div><div className="kpi-breakdown-table"><table><thead><tr>{definition.columns.map(column => <th key={column.key}>{column.label}</th>)}</tr></thead><tbody>{definition.rows.map((row, index) => <tr key={row.key ?? index}>{definition.columns.map((column, columnIndex) => <td key={column.key}>{columnIndex === 0 ? <strong>{breakdownValue(column, row[column.key])}</strong> : <span className={`performance-value ${breakdownTone(column.key, row[column.key])}`}>{breakdownValue(column, row[column.key])}</span>}</td>)}</tr>)}{!definition.rows.length && <tr><td colSpan={definition.columns.length} className="performance-empty">No records match the current filters.</td></tr>}</tbody></table></div></div>;
}

export default function KpiDashboard() {
  const [filters, setFilters] = useState({ date_from: '', date_to: '' });
  const [data, setData] = useState(null);
  const [options, setOptions] = useState({ available_filters: [], exhibitions: [], sales_executives: [], clients: [], departments: [], countries: [] });
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const token = localStorage.getItem('token') || sessionStorage.getItem('token');
      const params = { ...Object.fromEntries(Object.entries(filters).filter(([, value]) => value)), _t: Date.now() };
      const result = await axios.get('/api/dashboard/kpis', { params, headers: { Authorization: `Bearer ${token}` } });
      setData(result.data.data);
    } catch (err) { setError(err.response?.data?.message || err.response?.data?.detail || 'Unable to load KPI dashboard'); }
    finally { setLoading(false); }
  }, [filters]);
  useEffect(() => {
    const token = localStorage.getItem('token') || sessionStorage.getItem('token');
    axios.get('/api/dashboard/kpi-options', { headers: { Authorization: `Bearer ${token}` } }).then(r => setOptions(current => ({ ...r.data.data, countries: Array.from(new Set([...(current.countries || []), ...(r.data.data.countries || [])])).sort((a, b) => a.localeCompare(b)) }))).catch(() => {});
  }, []);
  useEffect(() => {
    let active = true;
    import('country-state-city').then(module => {
      if (!active) return;
      setOptions(current => ({ ...current, countries: Array.from(new Set([...(current.countries || []), ...module.Country.getAllCountries().map(item => item.name)])).sort((a, b) => a.localeCompare(b)) }));
    }).catch(() => {});
    return () => { active = false; };
  }, []);
  useEffect(() => { load(); const timer = setInterval(load, 5000); return () => clearInterval(timer); }, [load]);
  const select = (name, values, label) => <label>{label}<select value={filters[name] || ''} onChange={e => setFilters({ ...filters, [name]: e.target.value })}><option value="">All</option>{values.map(x => <option key={x.id ?? x} value={x.id ?? x}>{x.name ?? x}</option>)}</select></label>;
  const canFilter = name => options.available_filters?.includes(name);
  const setPeriod = period => {
    const end = new Date(); const start = new Date(end);
    if (period === 'month') start.setDate(1);
    if (period === 'quarter') start.setMonth(Math.floor(end.getMonth() / 3) * 3, 1);
    if (period === 'year') start.setMonth(0, 1);
    const iso = date => date.toISOString().slice(0, 10);
    setFilters({ ...filters, date_from: iso(start), date_to: iso(end) });
  };

  return <section className="part4-page">
    <div className="part4-heading"><div><h2>Business KPIs</h2></div><button onClick={() => load()}>Refresh now</button></div>
    <div className="part4-filters"><label>Period<select defaultValue="custom" onChange={e => e.target.value !== 'custom' && setPeriod(e.target.value)}><option value="custom">Custom</option><option value="month">This month</option><option value="quarter">This quarter</option><option value="year">This year</option></select></label><label>From<input type="date" value={filters.date_from || ''} onChange={e => setFilters({ ...filters, date_from: e.target.value })} /></label><label>To<input type="date" value={filters.date_to || ''} onChange={e => setFilters({ ...filters, date_to: e.target.value })} /></label>{canFilter('exhibition_id') && select('exhibition_id', options.exhibitions, 'Exhibition')}{canFilter('sales_executive_id') && select('sales_executive_id', options.sales_executives, 'Sales executive')}{canFilter('department') && select('department', options.departments, 'Department')}{canFilter('client_id') && select('client_id', options.clients, 'Client')}{canFilter('country') && select('country', options.countries, 'Country')}<button onClick={() => setFilters({ date_from: '', date_to: '' })}>Clear</button></div>
    {error && <p className="part4-error">{String(error)}</p>}
    {loading && !data ? <p>Loading KPIs…</p> : data && <>{(data.visible_groups || []).map(key => <div key={key} className="part4-section"><h3>{groups[key]}</h3><div className="part4-grid">{Object.entries(data[key] || {}).map(([metric, value]) => <article className="part4-card" key={metric}><span>{labels[metric] || metric.replaceAll('_', ' ')}</span><strong>{valueOf(metric, value)}</strong></article>)}</div><KpiBreakdown definition={data.breakdowns?.[key]} /></div>)}</>}
  </section>;
}
