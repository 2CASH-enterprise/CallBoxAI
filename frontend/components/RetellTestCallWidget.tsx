"use client";

/**
 * Widget de test vocal en direct (Web Call Retell, section 16 du cahier des
 * charges). Établit une connexion WebRTC directement dans le navigateur —
 * aucun numéro de téléphone, aucun Twilio nécessaire pour ce test.
 *
 * Migré le 28/12/2026 vers le SDK 3.x (RetellWebClient, transport
 * "gateway") suite au retrait de /v2/create-web-call par Retell. Limitation
 * confirmée dans le code source du SDK 3.0.5 : la voie "serveur mint le
 * jeton, le navigateur rejoint" (la seule possible ici, puisque la clé API
 * ne doit jamais être exposée au navigateur) n'émet plus "agent_start_talking"
 * / "agent_stop_talking" / "update" (transcription) — uniquement
 * call_started/call_ready/call_ended/error/audio. L'indicateur "l'agent
 * parle" et la transcription en direct ont donc été retirés : ce n'est pas
 * un choix, c'est ce que le SDK permet depuis cette migration forcée.
 */
import { useEffect, useRef, useState } from "react";
import { RetellWebClient } from "retell-client-js-sdk";
import { api, ApiError } from "@/lib/api";
import styles from "./RetellTestCallWidget.module.css";

type CallState = "idle" | "connecting" | "active" | "ended" | "error";

export function RetellTestCallWidget({
  organizationId,
  agentId,
  onClose,
}: {
  organizationId: string;
  agentId: string;
  onClose: () => void;
}) {
  const [state, setState] = useState<CallState>("idle");
  const [error, setError] = useState<string | null>(null);
  const clientRef = useRef<RetellWebClient | null>(null);

  useEffect(() => {
    const client = new RetellWebClient();
    clientRef.current = client;

    client.on("call_started", () => setState("active"));
    client.on("call_ended", () => setState("ended"));
    client.on("error", (message: string) => {
      setError(message || "Erreur pendant l'appel");
      setState("error");
      client.stopCall();
    });

    return () => {
      client.stopCall();
    };
  }, []);

  async function handleStart() {
    setError(null);
    setState("connecting");
    try {
      const { access_token, call_id, transport, ice_servers } = await api.createAgentTestCall(organizationId, agentId);
      await clientRef.current?.startCall({
        accessToken: access_token,
        callId: call_id,
        transport: (transport as "gateway" | undefined) || "gateway",
        iceServers: ice_servers,
      });
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "Impossible de démarrer le test vocal.";
      setError(message);
      setState("error");
    }
  }

  function handleStop() {
    clientRef.current?.stopCall();
    setState("ended");
  }

  return (
    <div className={styles.overlay} onClick={onClose}>
      <div className={styles.panel} onClick={(e) => e.stopPropagation()}>
        <div className={styles.header}>
          <h2>Test vocal en direct</h2>
          <button className={styles.closeButton} onClick={onClose}>×</button>
        </div>

        <p className={styles.hint}>
          Appel via votre micro/haut-parleur, dans le navigateur — aucun numéro de téléphone,
          aucun coût Twilio pour ce test.
        </p>

        {error && <div className={styles.error}>{error}</div>}

        <div className={styles.statusRow}>
          <span className={`${styles.statusDot} ${state === "active" ? styles.statusDotActive : ""}`} />
          <span>
            {state === "idle" && "Prêt à démarrer"}
            {state === "connecting" && "Connexion en cours…"}
            {state === "active" && "En communication — parlez normalement"}
            {state === "ended" && "Appel terminé"}
            {state === "error" && "Erreur"}
          </span>
        </div>

        {state === "active" && (
          <p className={styles.speakHint}>
            Il n'y a pas de bouton pour répondre : parlez simplement dans votre micro, normalement,
            comme un appel téléphonique classique. Si votre navigateur demande l'autorisation d'utiliser
            le micro, acceptez-la.
          </p>
        )}

        <div className={styles.actions}>
          {state === "idle" || state === "ended" || state === "error" ? (
            <button className={styles.startButton} onClick={handleStart}>
              {state === "idle" ? "Démarrer le test" : "Relancer"}
            </button>
          ) : (
            <button className={styles.stopButton} onClick={handleStop} disabled={state === "connecting"}>
              Terminer l'appel
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
