import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import {
  ErrorState,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
} from '../components/ui/Primitives';

const CLUSTER_COLORS = ['#14B8A6', '#38BDF8', '#F59E0B', '#A78BFA', '#FB7185', '#34D399'];

export function RouteClusteringPage() {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['ml-clusters'],
    queryFn: async () => (await api.get('/ml/clusters')).data,
  });

  if (isLoading) return <LoadingState message="Loading route clustering analysis..." />;
  if (error || !data) {
    return (
      <ErrorState
        message={(error as any)?.response?.data?.error || 'Could not load cluster report.'}
        onRetry={() => void refetch()}
      />
    );
  }

  if (!data.supported) {
    return (
      <Panel>
        <PanelHeader title="Route Clustering Unavailable" />
        <p className="text-sm text-amber-300">{data.reason}</p>
      </Panel>
    );
  }

  const pcaTraces = (data.clusters || []).map((c: any, idx: number) => {
    const members = (data.routes || []).filter((r: any) => r.cluster_id === c.cluster_id);
    return {
      x: members.map((m: any) => m.pca_x),
      y: members.map((m: any) => m.pca_y),
      text: members.map(
        (m: any) =>
          `${m.route_short_name}<br>Avg Hourly Demand: ${m.features.avg_hourly_demand ?? 'N/A'}<br>Trips/Day: ${m.features.scheduled_trips_weekday}`
      ),
      mode: 'markers+text',
      type: 'scatter',
      name: c.label,
      textposition: 'top center',
      textfont: { size: 10, color: '#CBD5E1' },
      marker: {
        size: 11,
        color: CLUSTER_COLORS[idx % CLUSTER_COLORS.length],
        opacity: 0.9,
      },
    };
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Route Clustering</h1>
        <p className="text-sm text-slate-400 mt-1">{data.disclaimer}</p>
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED']}
        note={`Algorithm: ${data.algorithm} (k=${data.selected_k}, silhouette=${data.silhouette_score}) · DBSCAN alt: ${data.alternative_evaluated?.clusters_found} clusters`}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiMetric label="Primary Algorithm" value={data.algorithm} meta={`Selected k = ${data.selected_k}`} accent="teal" />
        <KpiMetric
          label="Silhouette Separation"
          value={data.silhouette_score}
          meta="Scaled feature space [-1, +1]"
          accent="sky"
        />
        <KpiMetric
          label="Clustered Routes"
          value={(data.routes || []).length}
          meta="Routes with complete profile features"
        />
        <KpiMetric
          label="DBSCAN Alternative"
          value={`${data.alternative_evaluated?.clusters_found ?? 0} groups`}
          meta={`${data.alternative_evaluated?.noise_routes ?? 0} density outliers (eps=${data.alternative_evaluated?.eps})`}
          accent="amber"
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-7">
          <PanelHeader
            title="PCA 2D Structural Peer Projection"
            subtitle={`Explained variance: PC1 ${((data.pca_explained_variance_ratio?.[0] || 0) * 100).toFixed(1)}%, PC2 ${((data.pca_explained_variance_ratio?.[1] || 0) * 100).toFixed(1)}%`}
          />
          <PlotlyChart
            height={380}
            data={pcaTraces}
            layout={{
              xaxis: { title: { text: 'Principal Component 1' } },
              yaxis: { title: { text: 'Principal Component 2' } },
            }}
          />
        </Panel>

        <Panel className="lg:col-span-5">
          <PanelHeader
            title="KMeans Configuration Comparison"
            subtitle="Silhouette separation score across candidate cluster counts."
          />
          <PlotlyChart
            height={380}
            data={[
              {
                x: (data.k_comparisons || []).map((k: any) => `k = ${k.k}`),
                y: (data.k_comparisons || []).map((k: any) => k.silhouette_score),
                type: 'bar',
                marker: {
                  color: (data.k_comparisons || []).map((k: any) =>
                    k.k === data.selected_k ? '#14B8A6' : '#334155'
                  ),
                },
                name: 'Silhouette Score',
              },
            ]}
            layout={{
              yaxis: { title: { text: 'Silhouette Score' } },
            }}
          />
        </Panel>
      </div>

      {/* PCA Loadings & KMeans vs DBSCAN Comparison */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-7">
          <PanelHeader
            title="PCA Feature Loadings"
            subtitle="Standardized feature weights explaining each axis of the 2D projection."
          />
          {(data.pca_loadings || []).length === 0 ? (
            <p className="text-xs text-slate-400">PCA loadings unavailable for this dataset.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                    <th className="py-2 pr-4 font-medium">Feature</th>
                    <th className="py-2 pr-4 font-medium text-right">PC1 Loading</th>
                    <th className="py-2 font-medium text-right">PC2 Loading</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                  {data.pca_loadings.map((l: any) => (
                    <tr key={l.feature}>
                      <td className="py-2 pr-4 font-sans text-slate-200">
                        {String(l.feature).replace(/_/g, ' ')}
                      </td>
                      <td
                        className={`py-2 pr-4 text-right ${
                          l.pc1_loading >= 0 ? 'text-teal-300' : 'text-amber-300'
                        }`}
                      >
                        {l.pc1_loading >= 0 ? `+${l.pc1_loading}` : l.pc1_loading}
                      </td>
                      <td
                        className={`py-2 text-right ${
                          l.pc2_loading >= 0 ? 'text-sky-300' : 'text-amber-300'
                        }`}
                      >
                        {l.pc2_loading >= 0 ? `+${l.pc2_loading}` : l.pc2_loading}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel className="lg:col-span-5 space-y-3">
          <PanelHeader
            title="KMeans vs DBSCAN Method Comparison"
            subtitle="Structural partitioning vs density-based outlier isolation."
          />
          <p className="text-xs text-slate-300 leading-relaxed">
            {data.alternative_evaluated?.comparison_note ||
              `KMeans selected k=${data.selected_k}; DBSCAN identified ${data.alternative_evaluated?.clusters_found ?? 0} density core groups and ${data.alternative_evaluated?.noise_routes ?? 0} outlier corridors.`}
          </p>
          <div className="pt-2 border-t border-slate-400/15 text-xs">
            <div className="text-slate-400 mb-1.5">DBSCAN Density Outliers (label -1)</div>
            {(data.alternative_evaluated?.outlier_route_names || []).length === 0 ? (
              <span className="text-slate-300">No isolated density outliers detected at eps={data.alternative_evaluated?.eps}.</span>
            ) : (
              <div className="flex flex-wrap gap-2">
                {data.alternative_evaluated.outlier_route_names.map((name: string) => (
                  <span
                    key={name}
                    className="px-2 py-0.5 rounded bg-[#0F192B] border border-amber-400/25 font-mono text-amber-300"
                  >
                    {name}
                  </span>
                ))}
              </div>
            )}
          </div>
        </Panel>
      </div>

      {/* Original-unit cluster summaries */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {(data.clusters || []).map((c: any, idx: number) => (
          <Panel key={c.cluster_id}>
            <PanelHeader
              title={`${c.label} — ${c.size} Routes`}
              subtitle={c.explanation}
              kicker={`Cluster ID ${c.cluster_id}`}
            />
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs mb-4">
              {Object.entries(c.feature_means || {}).map(([feat, val]: [string, any]) => (
                <div key={feat}>
                  <div className="text-slate-400 truncate">{feat.replace(/_/g, ' ')}</div>
                  <div
                    className="font-mono font-semibold text-sm tabular-nums mt-0.5"
                    style={{ color: CLUSTER_COLORS[idx % CLUSTER_COLORS.length] }}
                  >
                    {val}
                  </div>
                </div>
              ))}
            </div>
            <div className="pt-3 border-t border-slate-400/15 text-xs text-slate-300">
              <span className="text-slate-400 mr-2">Members:</span>
              {c.member_routes.join(' · ')}
            </div>
          </Panel>
        ))}
      </div>

      <Panel>
        <PanelHeader title="Route Cluster Membership Table" />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                <th className="py-2 pr-4 font-medium">Route</th>
                <th className="py-2 pr-4 font-medium">KMeans Peer Group</th>
                <th className="py-2 pr-4 font-medium">DBSCAN Role</th>
                <th className="py-2 pr-4 font-medium text-right">Avg Hourly Demand</th>
                <th className="py-2 pr-4 font-medium text-right">Trips / Weekday</th>
                <th className="py-2 pr-4 font-medium text-right">Length (km)</th>
                <th className="py-2 font-medium text-right">Stops</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {(data.routes || []).map((r: any) => (
                <tr key={r.route_id} className="hover:bg-slate-800/40">
                  <td className="py-2.5 pr-4">
                    <Link
                      to={`/intelligence?route=${encodeURIComponent(r.route_id)}`}
                      className="font-mono font-semibold text-teal-400 hover:underline"
                    >
                      {r.route_short_name}
                    </Link>
                  </td>
                  <td className="py-2.5 pr-4 text-xs text-sky-400">{r.cluster_label}</td>
                  <td
                    className={`py-2.5 pr-4 text-xs font-mono ${
                      r.dbscan_cluster_id === -1 ? 'text-amber-300' : 'text-slate-300'
                    }`}
                  >
                    {r.dbscan_label || (r.dbscan_cluster_id === -1 ? 'Density Outlier' : `Core ${r.dbscan_cluster_id}`)}
                  </td>
                  <td className="py-2.5 pr-4 text-right font-mono tabular-nums">
                    {r.features.avg_hourly_demand ?? 'N/A'}
                  </td>
                  <td className="py-2.5 pr-4 text-right font-mono tabular-nums">
                    {r.features.scheduled_trips_weekday}
                  </td>
                  <td className="py-2.5 pr-4 text-right font-mono tabular-nums">
                    {r.features.route_length_km}
                  </td>
                  <td className="py-2.5 text-right font-mono tabular-nums">
                    {r.features.stop_count}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
