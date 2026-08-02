import { useEffect, useState } from 'react';
import { CheckCircle2, CircleDotDashed, RefreshCw, TrendingUp, UserCheck, Users, XCircle } from 'lucide-react';
import axios from 'axios';

const API_URL = 'http://localhost:8000/api/admin/dashboard/leads/summary';

export default function LeadSalesSummary() {
  const [filters, setFilters] = useState({ startDate: '', endDate: '', exhibition: 'all' });
  const [summary, setSummary] = useState(null);
  const [exhibitions, setExhibitions] = useState([]);
  const [lastRefreshed, setLastRefreshed] = useState('Loading…');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const token = localStorage.getItem('token') || sessionStorage.getItem('token');
    const loadSummary = () => {
      setLoading(true);
      axios.get(API_URL, {
        headers: { Authorization: `Bearer ${token}` },
        params: { start_date: filters.startDate || undefined, end_date: filters.endDate || undefined, exhibition: filters.exhibition },
      })
        .then(({ data }) => {
          if (cancelled) return;
          setSummary(data);
          setExhibitions(data.exhibitions || []);
          setLastRefreshed(new Date(data.refreshed_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }));
          setError('');
        })
        .catch((requestError) => {
          if (!cancelled) setError(requestError.response?.data?.detail || 'Unable to load lead sales data.');
        })
        .finally(() => { if (!cancelled) setLoading(false); });
    };
    loadSummary();
    const timer = window.setInterval(loadSummary, 5 * 60 * 1000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [filters]);

  const metrics = summary || { total_leads: 0, active_leads: 0, new_leads: 0, lost_leads: 0, converted_leads: 0 };
  const items = [
    { label: 'Total Leads', value: metrics.total_leads, icon: Users, tone: '#2563eb', background: '#eff6ff' },
    { label: 'Active Leads', value: metrics.active_leads, icon: CircleDotDashed, tone: '#7c3aed', background: '#f5f3ff' },
    { label: 'New Leads', value: metrics.new_leads, icon: UserCheck, tone: '#059669', background: '#ecfdf5' },
    { label: 'Lost Leads', value: metrics.lost_leads, icon: XCircle, tone: '#dc2626', background: '#fef2f2' },
    { label: 'Converted Leads', value: metrics.converted_leads, icon: CheckCircle2, tone: '#d97706', background: '#fffbeb' },
  ];
  const chartItems = [
    { label: 'New', value: metrics.new_leads, color: '#2563eb' },
    { label: 'Active', value: metrics.active_leads, color: '#7c3aed' },
    { label: 'Converted', value: metrics.converted_leads, color: '#059669' },
    { label: 'Lost', value: metrics.lost_leads, color: '#dc2626' },
  ];
  const chartMax = Math.max(...chartItems.map((item) => item.value), 1);
  const conversionRate = metrics.total_leads ? Math.round((metrics.converted_leads / metrics.total_leads) * 100) : 0;

  return (
    <section style={styles.widget} aria-label="Lead sales summary">
      <div style={styles.header}>
        <div>
          <p style={styles.eyebrow}>SALES OVERVIEW</p>
          <h2 style={styles.title}>Lead sales summary</h2>
          <p style={styles.description}>Live totals from the leads database, filtered to your authorized access.</p>
        </div>
        <span style={styles.refresh}><RefreshCw size={14} style={loading ? styles.spinning : undefined} /> {loading ? 'Updating…' : `Updated ${lastRefreshed}`}</span>
      </div>
      <div style={styles.filters}>
        <label style={styles.filterLabel}>From<input type="date" value={filters.startDate} onChange={(event) => setFilters({ ...filters, startDate: event.target.value })} style={styles.input} /></label>
        <label style={styles.filterLabel}>To<input type="date" value={filters.endDate} min={filters.startDate} onChange={(event) => setFilters({ ...filters, endDate: event.target.value })} style={styles.input} /></label>
        <label style={styles.filterLabel}>Exhibition<select value={filters.exhibition} onChange={(event) => setFilters({ ...filters, exhibition: event.target.value })} style={styles.input}><option value="all">All exhibitions</option>{exhibitions.map((exhibition) => <option key={exhibition} value={exhibition}>{exhibition}</option>)}</select></label>
      </div>
      {error ? <p style={styles.error}>{error}</p> : <div style={styles.metricGrid}>{items.map(({ label, value, icon: Icon, tone, background }) => <article key={label} style={styles.metric}><span style={{ ...styles.metricIcon, color: tone, background }}><Icon size={19} /></span><p style={styles.metricLabel}>{label}</p><strong style={styles.metricValue}>{value.toLocaleString()}</strong></article>)}</div>}
      {!error && summary && <div style={styles.charts}>
        <article style={styles.chartPanel}>
          <div style={styles.chartHeader}><div><h3 style={styles.chartTitle}>Lead status</h3><p style={styles.chartSubtitle}>Current pipeline distribution</p></div><BarChartLegend /></div>
          <div style={styles.bars}>{chartItems.map((item) => <div key={item.label} style={styles.barRow}><span style={styles.barLabel}>{item.label}</span><div style={styles.barTrack}><span style={{ ...styles.barFill, width: `${(item.value / chartMax) * 100}%`, background: item.color }} /></div><strong style={styles.barValue}>{item.value.toLocaleString()}</strong></div>)}</div>
        </article>
        <article style={styles.conversionPanel}>
          <span style={styles.trendIcon}><TrendingUp size={21} /></span>
          <p style={styles.metricLabel}>Lead conversion rate</p>
          <strong style={styles.conversionValue}>{conversionRate}%</strong>
          <div style={styles.conversionTrack}><span style={{ ...styles.conversionFill, width: `${conversionRate}%` }} /></div>
          <p style={styles.chartSubtitle}>{metrics.converted_leads.toLocaleString()} of {metrics.total_leads.toLocaleString()} leads converted</p>
        </article>
      </div>}
      <p style={styles.note}>{summary ? 'Data source: SQLite leads table.' : 'Loading dashboard data…'}</p>
    </section>
  );
}

function BarChartLegend() {
  return <span style={styles.liveBadge}>LIVE</span>;
}

const styles = {
  widget: { marginTop: 32, padding: '26px', border: '1px solid #e2e8f0', borderRadius: 14, background: 'white', boxShadow: '0 4px 20px rgba(15,23,42,.04)' }, header: { display: 'flex', justifyContent: 'space-between', alignItems: 'start', gap: 20, flexWrap: 'wrap' }, eyebrow: { margin: 0, color: '#64748b', fontSize: 11, fontWeight: 750, letterSpacing: '.1em' }, title: { margin: '5px 0 4px', color: '#172033', fontSize: 21, letterSpacing: '-.025em' }, description: { margin: 0, color: '#64748b', fontSize: 13 }, refresh: { display: 'flex', alignItems: 'center', gap: 6, color: '#64748b', fontSize: 12, whiteSpace: 'nowrap' }, spinning: { animation: 'spin 1s linear infinite' }, filters: { display: 'flex', flexWrap: 'wrap', gap: 12, margin: '22px 0 20px', padding: 14, borderRadius: 10, background: '#f8fafc' }, filterLabel: { display: 'grid', gap: 5, color: '#64748b', fontSize: 11, fontWeight: 700 }, input: { minWidth: 145, padding: '8px 9px', border: '1px solid #cbd5e1', borderRadius: 7, background: 'white', color: '#172033', font: 'inherit', fontSize: 13 }, metricGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(145px, 1fr))', gap: 12 }, metric: { padding: 16, border: '1px solid #e5eaf1', borderRadius: 10, background: '#fff' }, metricIcon: { display: 'inline-grid', placeItems: 'center', width: 34, height: 34, borderRadius: 9 }, metricLabel: { margin: '12px 0 4px', color: '#64748b', fontSize: 12, fontWeight: 650 }, metricValue: { color: '#172033', fontSize: 25, letterSpacing: '-.04em' }, charts: { display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(210px, 1fr)', gap: 14, marginTop: 16 }, chartPanel: { padding: 20, border: '1px solid #e5eaf1', borderRadius: 11 }, conversionPanel: { padding: 20, borderRadius: 11, background: '#f0fdf4', border: '1px solid #bbf7d0' }, chartHeader: { display: 'flex', justifyContent: 'space-between', gap: 12 }, chartTitle: { margin: 0, color: '#172033', fontSize: 15 }, chartSubtitle: { margin: '4px 0 0', color: '#8290a8', fontSize: 11 }, liveBadge: { alignSelf: 'start', padding: '3px 7px', borderRadius: 10, background: '#ecfdf5', color: '#047857', fontSize: 9, fontWeight: 800, letterSpacing: '.08em' }, bars: { display: 'grid', gap: 12, marginTop: 19 }, barRow: { display: 'grid', gridTemplateColumns: '70px minmax(70px, 1fr) 40px', alignItems: 'center', gap: 10 }, barLabel: { color: '#64748b', fontSize: 12 }, barTrack: { height: 8, overflow: 'hidden', borderRadius: 10, background: '#eef2f7' }, barFill: { display: 'block', minWidth: 2, height: '100%', borderRadius: 10, transition: 'width .2s ease' }, barValue: { color: '#334155', fontSize: 12, textAlign: 'right' }, trendIcon: { display: 'grid', placeItems: 'center', width: 38, height: 38, borderRadius: 10, background: '#dcfce7', color: '#059669' }, conversionValue: { display: 'block', marginTop: 5, color: '#166534', fontSize: 38, letterSpacing: '-.05em' }, conversionTrack: { height: 7, margin: '15px 0 10px', overflow: 'hidden', borderRadius: 8, background: '#d1fae5' }, conversionFill: { display: 'block', height: '100%', borderRadius: 8, background: '#16a34a', transition: 'width .2s ease' }, note: { margin: '16px 0 0', color: '#94a3b8', fontSize: 11 }, error: { margin: 0, padding: 12, borderRadius: 8, background: '#fef2f2', color: '#b91c1c', fontSize: 13 },
};
