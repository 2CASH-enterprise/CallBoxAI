"use client";

import { useEffect, useState } from "react";
import { BedDouble, Target, Headphones, PhoneIncoming, CheckCircle2, Clock } from "lucide-react";
import styles from "./DashboardPreview.module.css";

const SAMPLE_AGENTS = [
  { name: "Agent Réceptionniste Hôtel", category: "Hôtellerie", icon: BedDouble, bg: "#E3F8EF", color: "#12B886" },
  { name: "Agent Prospection Commerciale", category: "Prospection", icon: Target, bg: "#EBE9FC", color: "#6E62E5" },
  { name: "Agent Service Client", category: "Service client", icon: Headphones, bg: "#FBF0DF", color: "#E8A23D" },
];

const SAMPLE_CALLS = [
  { caller: "+33 6 12 34 56 78", topic: "Réservation confirmée", duration: "2:14", tag: "Traité", color: "#12B886" },
  { caller: "+33 6 45 78 12 09", topic: "Demande de RDV cabinet", duration: "1:47", tag: "Traité", color: "#12B886" },
  { caller: "+33 6 88 21 40 33", topic: "Réclamation — transfert humain", duration: "0:52", tag: "Transféré", color: "#E8A23D" },
];

const SAMPLE_STATS = [
  { label: "Appels aujourd'hui", value: "47", icon: PhoneIncoming },
  { label: "Résolus sans transfert", value: "89%", icon: CheckCircle2 },
  { label: "Temps de réponse moyen", value: "1.4s", icon: Clock },
];

const VIEWS = ["Agents actifs", "Appels du jour", "Suivi en direct"] as const;

export function DashboardPreview() {
  const [viewIndex, setViewIndex] = useState(0);

  useEffect(() => {
    const interval = setInterval(() => setViewIndex((i) => (i + 1) % VIEWS.length), 3800);
    return () => clearInterval(interval);
  }, []);

  return (
    <div className={styles.frame}>
      <div className={styles.frameBar}>
        <span className={styles.dot} style={{ background: "#E0554F" }} />
        <span className={styles.dot} style={{ background: "#E8A23D" }} />
        <span className={styles.dot} style={{ background: "#12B886" }} />
        <span className={styles.frameLabel}>{VIEWS[viewIndex]}</span>
        <div className={styles.frameTabs}>
          {VIEWS.map((v, i) => (
            <span key={v} className={`${styles.frameTabDot} ${i === viewIndex ? styles.frameTabDotActive : ""}`} />
          ))}
        </div>
      </div>

      <div className={styles.frameBody} key={viewIndex}>
        {viewIndex === 0 &&
          SAMPLE_AGENTS.map((agent) => (
            <div key={agent.name} className={styles.card}>
              <div className={styles.cardTop}>
                <span className={styles.avatar} style={{ background: agent.bg }}>
                  <agent.icon size={17} color={agent.color} strokeWidth={2} />
                </span>
                <span className={styles.activeDot} />
              </div>
              <div className={styles.cardName}>{agent.name}</div>
              <div className={styles.cardCategory}>{agent.category}</div>
            </div>
          ))}

        {viewIndex === 1 &&
          SAMPLE_CALLS.map((call) => (
            <div key={call.caller} className={styles.callRow}>
              <div>
                <div className={styles.callTopic}>{call.topic}</div>
                <div className={styles.callMeta}>{call.caller} · {call.duration}</div>
              </div>
              <span className={styles.callTag} style={{ color: call.color, background: `${call.color}18` }}>
                {call.tag}
              </span>
            </div>
          ))}

        {viewIndex === 2 &&
          SAMPLE_STATS.map((stat) => (
            <div key={stat.label} className={styles.statCard}>
              <stat.icon size={16} color="var(--color-muted)" strokeWidth={1.8} />
              <div className={styles.statValue}>{stat.value}</div>
              <div className={styles.statLabel}>{stat.label}</div>
            </div>
          ))}
      </div>
    </div>
  );
}
