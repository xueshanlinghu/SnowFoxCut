import { useEffect, useState } from "react";
import {
  CheckCircle2,
  CircleAlert,
  RefreshCw,
  Download,
  Plug,
  LoaderCircle,
} from "lucide-react";
import { type Catalog, type Config } from "./settings";
import { txt as t, errorText } from "./i18n";
import { request } from "./model";
import type { TaskController } from "./useTasks";
type Environment = {
  cli: string;
  signed: boolean;
  ffmpeg: string;
  ffprobe: string;
  transcribers: Record<
    string,
    { name: string; installed: boolean; runtime: boolean; bytes: number }
  >;
  models: Record<string, string[]>;
};
type Usage = {
  calls: number;
  input: number;
  output: number;
  cached: number;
  unknown: number;
};
export function AgentSettings({
  catalog,
  submit,
  job,
  tasks,
}: {
  catalog: Catalog;
  submit: (data: Config) => void;
  job: string;
  tasks: TaskController;
}) {
  const { config } = catalog;
  const [transcriber, setTranscriber] = useState(config.transcriber);
  const [agent, setAgent] = useState(config.agent),
    [env, setEnv] = useState<Environment>(),
    [usage, setUsage] = useState<Usage>();
  const choice = env?.transcribers?.[transcriber];
  const [checking, setChecking] = useState(true),
    [failure, fail] = useState(""),
    [testing, setTesting] = useState(false),
    [success, passed] = useState(false);
  const [manual, custom] = useState(false);
  const models = env?.models ?? {};
  const typed =
    manual || (!!agent.model && !Object.hasOwn(models, agent.model));
  const efforts =
    Object.hasOwn(models, agent.model) && models[agent.model].length
      ? models[agent.model]
      : catalog.efforts;
  const invalid =
    (!!agent.model && !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$/.test(agent.model)) ||
    (typed && !agent.model) ||
    (!!agent.effort && !efforts.includes(agent.effort));
  const downloading = tasks.task?.kind === "download" && tasks.busy;
  function change(next: typeof agent) {
    setAgent(next);
    passed(false);
    fail("");
  }
  async function inspect() {
    setChecking(true);
    fail("");
    try {
      setEnv(await request<Environment>("/environment"));
    } catch (e) {
      fail(errorText(e));
    } finally {
      setChecking(false);
    }
  }
  useEffect(() => {
    void inspect();
  }, [downloading]);
  useEffect(() => {
    if (job)
      request<Usage>("/" + job + "/usage")
        .then(setUsage)
        .catch((e) => fail(errorText(e)));
  }, [job, tasks.busy]);
  async function test() {
    setTesting(true);
    passed(false);
    fail("");
    try {
      await request("/agent-test", agent);
      passed(true);
    } catch (e) {
      fail(errorText(e));
    } finally {
      setTesting(false);
    }
  }
  function indicator(good: boolean, text: string, detail?: string) {
    return (
      <div className="pref-check" title={detail}>
        {good ? <CheckCircle2 /> : <CircleAlert className="bad" />}
        <span>{text}</span>
        <small>{detail || t(good ? "available" : "unavailable")}</small>
      </div>
    );
  }
  return (
    <div className="pref-content">
      <div className="pref-row">
        <h3>Codex CLI</h3>
        {env && (
          <span className={"pref-badge " + (env.signed ? "" : "bad")}>
            {t(env.signed ? "signedIn" : "loginNeeded")}
          </span>
        )}
        <button
          type="button"
          className="pref-link"
          disabled={checking || testing || downloading}
          onClick={inspect}
        >
          <RefreshCw className={checking ? "spin" : ""} />
          {t(checking ? "scanning" : "rescan")}
        </button>
      </div>
      <div className="pref-grid agent-fields">
        <label>
          {t("chooseModel")}
          <select
            id="agent-model"
            disabled={testing || checking}
            value={typed ? "@custom" : agent.model}
            onChange={(e) => {
              const v = e.target.value;
              custom(v === "@custom");
              change({ ...agent, model: v === "@custom" ? "" : v, effort: "" });
            }}
          >
            <option value="">{t("modelDefault")}</option>
            {Object.keys(models).map((k) => (
              <option key={k}>{k}</option>
            ))}
            <option value="@custom">{t("manualModel")}</option>
          </select>
        </label>
        <label>
          {t("reasoning")}
          <select
            id="agent-effort"
            disabled={testing || checking}
            value={agent.effort}
            onChange={(e) => change({ ...agent, effort: e.target.value })}
          >
            <option value="">{t("modelDefault")}</option>
            {agent.effort && !efforts.includes(agent.effort) && (
              <option disabled>{agent.effort}</option>
            )}
            {efforts.map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
      </div>
      {typed && (
        <input
          id="custom-model"
          aria-label={t("manualModel")}
          placeholder={t("modelPlaceholder")}
          value={agent.model}
          disabled={testing}
          onChange={(e) => change({ ...agent, model: e.target.value.trim() })}
        />
      )}
      {invalid && agent.model && (
        <small className="bad">
          {t(
            agent.effort && !efforts.includes(agent.effort)
              ? "effortInvalid"
              : "模型名称无效",
          )}
        </small>
      )}
      <div className="pref-row test-row">
        <button
          type="button"
          className="pref-test"
          onClick={test}
          disabled={
            testing || checking || !env?.signed || invalid || tasks.busy
          }
        >
          {testing ? <LoaderCircle className="spin" /> : <Plug />}
          {t(testing ? "testing" : "testAgent")}
        </button>
        {success ? (
          <span className="pref-badge">{t("testPassed")}</span>
        ) : (
          env?.signed && <span className="test-cost">{t("testHint")}</span>
        )}
      </div>
      {failure && <p role="alert">{failure}</p>}
      {env && (
        <>
          <section className="pref-section">
            <h3>{t("health")}</h3>
            <div className="pref-grid">
              {indicator(
                !!env.cli,
                "Codex CLI",
                env.cli.replace("codex-cli ", ""),
              )}
              {indicator(
                !!choice?.runtime,
                transcriber === "whisper" ? "MLX Whisper" : "MLX Qwen3-ASR",
              )}
              {indicator(!!env.ffmpeg, "FFmpeg", env.ffmpeg.split(" ")[2])}
              {indicator(!!env.ffprobe, "FFprobe", env.ffprobe.split(" ")[2])}
            </div>
            {!env.signed && <p>{t("setupCli")}</p>}
            {(!env.ffmpeg || !env.ffprobe) && <p>{t("setupFF")}</p>}
            {!choice?.runtime && <p>{t("setupRuntime")}</p>}
          </section>
          <section className="pref-section pref-model">
            <div className="pref-row">
              <h3>
                <label htmlFor="asr-model">{t("transcriber")}</label>
              </h3>
              <select
                id="asr-model"
                value={transcriber}
                disabled={checking || downloading}
                onChange={(e) => setTranscriber(e.target.value)}
              >
                {Object.entries(env.transcribers).map(([key, m]) => (
                  <option key={key} value={key}>
                    {key === "whisper" ? "Whisper Large v3 Turbo" : m.name}
                    {key === catalog.recommendedTranscriber
                      ? " · " + t("recommended")
                      : ""}
                  </option>
                ))}
              </select>
              {choice?.installed && (
                <span className="pref-badge">
                  {t("available")} · {(choice.bytes / 1e9).toFixed(2)} GB
                </span>
              )}
              <button
                type="button"
                className="pref-link"
                disabled={tasks.busy || testing || checking}
                onClick={() => {
                  if (!choice?.installed || confirm(t("repairAsk")))
                    void tasks.submit("/model-download", { transcriber });
                }}
              >
                <Download />
                {t(
                  downloading
                    ? "download"
                    : choice?.installed
                      ? "repair"
                      : "install",
                )}
              </button>
            </div>

            {!choice?.installed && (
              <small>
                {t("downloadHint", {
                  size:
                    transcriber === "whisper"
                      ? "1.6"
                      : transcriber === "qwen-small"
                        ? "3.7"
                        : "6.5",
                })}
              </small>
            )}
            {downloading && (
              <div className="pref-row">
                <LoaderCircle className="spin" />
                <small>
                  {t("elapsedTime", {
                    n: Math.floor(tasks.task!.elapsed) + " s",
                  })}
                </small>
                <button type="button" onClick={tasks.cancel}>
                  {t("stop")}
                </button>
              </div>
            )}
            {tasks.task?.kind === "download" && tasks.task.error && (
              <p role="alert">{errorText(tasks.task.error)}</p>
            )}
          </section>
        </>
      )}
      {usage && (
        <section className="pref-section">
          <h3>{t("usageTitle")}</h3>
          <div className="pref-stats">
            {(
              [
                ["calls", usage.calls],
                ["tokensIn", usage.input],
                ["tokensOut", usage.output],
                ["cachedTokens", usage.cached],
              ] as const
            ).map(([k, v]) => (
              <div key={k}>
                <small>{t(k)}</small>
                <b>{v.toLocaleString()}</b>
              </div>
            ))}
          </div>
          {usage.unknown > 0 && (
            <small>{t("usageMissing", { n: usage.unknown })}</small>
          )}
        </section>
      )}
      <div className="cc-actions">
        <button
          type="submit"
          className="primary"
          disabled={
            testing ||
            invalid ||
            checking ||
            downloading ||
            (transcriber !== config.transcriber &&
              (!choice?.installed || !choice.runtime))
          }
          onClick={() => submit({ ...config, agent, transcriber })}
        >
          {t("saveSettings")}
        </button>
      </div>
    </div>
  );
}
