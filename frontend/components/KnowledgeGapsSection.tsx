"use client";

import { useEffect, useState } from "react";
import { HelpCircle, CheckCircle2, Trash2 } from "lucide-react";
import { useOrganization } from "@/lib/OrganizationContext";
import { api, KnowledgeGap } from "@/lib/api";
import styles from "@/app/knowledge/knowledge.module.css";

export function KnowledgeGapsSection() {
  const { currentOrg } = useOrganization();
  const [gaps, setGaps] = useState<KnowledgeGap[]>([]);
  const [loading, setLoading] = useState(true);
  const [showResolved, setShowResolved] = useState(false);

  function load() {
    if (!currentOrg) return;
    setLoading(true);
    api
      .listKnowledgeGaps(currentOrg.organization_id, showResolved ? undefined : false)
      .then(setGaps)
      .finally(() => setLoading(false));
  }

  useEffect(load, [currentOrg, showResolved]);

  async function handleResolve(gap: KnowledgeGap) {
    if (!currentOrg) return;
    await api.resolveKnowledgeGap(currentOrg.organization_id, gap.id);
    load();
  }

  async function handleDelete(gap: KnowledgeGap) {
    if (!currentOrg) return;
    await api.deleteKnowledgeGap(currentOrg.organization_id, gap.id);
    load();
  }

  if (!currentOrg || loading) return null;
  if (gaps.length === 0 && !showResolved) return null; // rien à signaler, pas la peine d'occuper de l'espace

  return (
    <div className={styles.section}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
        <div className={styles.sectionHeader} style={{ marginBottom: 0, display: "flex", alignItems: "center", gap: 6 }}>
          <HelpCircle size={14} /> Questions sans réponse ({gaps.filter((g) => !g.resolved).length})
        </div>
        <button
          onClick={() => setShowResolved(!showResolved)}
          style={{ fontSize: 12, color: "var(--color-muted)", background: "none", border: "none", cursor: "pointer", textDecoration: "underline" }}
        >
          {showResolved ? "Masquer les résolues" : "Voir aussi les résolues"}
        </button>
      </div>
      <p style={{ fontSize: 13, color: "var(--color-muted)", marginBottom: 16 }}>
        Votre agent a signalé ces questions, posées par de vrais interlocuteurs, auxquelles il n&apos;a pas su
        répondre faute d&apos;information dans cette base. Ajoutez l&apos;information manquante, puis marquez la
        question comme traitée.
      </p>

      {gaps.length === 0 ? (
        <p style={{ fontSize: 13, color: "var(--color-muted)" }}>Aucune question en attente.</p>
      ) : (
        gaps.map((gap) => (
          <div
            key={gap.id}
            style={{
              display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12,
              padding: "12px 0", borderBottom: "1px solid var(--color-line)",
            }}
          >
            <div>
              <p style={{ fontSize: 13.5, marginBottom: 4, opacity: gap.resolved ? 0.5 : 1 }}>{gap.question}</p>
              <p style={{ fontSize: 11.5, color: "var(--color-muted)" }}>
                {new Date(gap.created_at).toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })}
                {gap.resolved && " · Traitée"}
              </p>
            </div>
            <div style={{ display: "flex", gap: 8, flexShrink: 0 }}>
              {!gap.resolved && (
                <button
                  onClick={() => handleResolve(gap)}
                  title="Marquer comme traitée"
                  style={{
                    display: "flex", alignItems: "center", gap: 4, fontSize: 11.5, color: "var(--color-signal)",
                    background: "var(--color-signal-soft)", border: "none", borderRadius: 20, padding: "4px 10px", cursor: "pointer",
                  }}
                >
                  <CheckCircle2 size={12} /> Traitée
                </button>
              )}
              <button
                onClick={() => handleDelete(gap)}
                title="Supprimer"
                style={{
                  display: "flex", alignItems: "center", fontSize: 11.5, color: "var(--color-muted)",
                  background: "none", border: "1px solid var(--color-line)", borderRadius: 20, padding: "4px 8px", cursor: "pointer",
                }}
              >
                <Trash2 size={12} />
              </button>
            </div>
          </div>
        ))
      )}
    </div>
  );
}
