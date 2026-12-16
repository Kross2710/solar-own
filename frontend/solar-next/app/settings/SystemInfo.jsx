"use client";
import {useEffect,useState} from "react";
import {usePreferences} from "../i18n/context";
import {fmtBytes,fmtUptime} from "../shared/format";

export default function SystemInfo() {
  const {t}=usePreferences();
  const [sys,setSys]=useState(null);
  useEffect(()=>{
    const controller=new AbortController();
    fetch("/api/system",{cache:"no-store",signal:controller.signal})
      .then(response=>response.ok?response.json():null)
      .then(data=>{if(!controller.signal.aborted&&data)setSys(data);})
      .catch(()=>{});
    return ()=>controller.abort();
  },[]);
  const version=sys?.version||{};
  const system=sys?.system||{};
  return <section className="panel system-info" aria-labelledby="system-title">
    <h2 id="system-title">{t("System")}</h2>
    <dl className="sys-grid">
      <div><dt>{t("Software version")}</dt><dd>{version.semver?`v${version.semver}${version.release?` · ${version.release.slice(0,7)}`:""}`:(version.release?version.release.slice(0,12):"—")}</dd></div>
      <div><dt>{t("Started")}</dt><dd>{version.started_at?new Date(version.started_at).toLocaleString():"—"}</dd></div>
      <div><dt>Python</dt><dd>{version.python??"—"}</dd></div>
      <div><dt>{t("Hostname")}</dt><dd>{system.hostname??"—"}</dd></div>
      <div><dt>{t("Operating system")}</dt><dd>{system.os?`${system.os} · ${system.arch}`:"—"}</dd></div>
      <div><dt>{t("CPU")}</dt><dd>{system.cpu_count??"—"}</dd></div>
      <div><dt>{t("Load")}</dt><dd>{system.load?system.load.join(" / "):"—"}</dd></div>
      <div><dt>{t("Memory")}</dt><dd>{system.mem_available_bytes!=null?`${fmtBytes(system.mem_available_bytes)} / ${fmtBytes(system.mem_total_bytes)}`:"—"}</dd></div>
      <div><dt>{t("Disk free")}</dt><dd>{system.disk_free_bytes!=null?`${fmtBytes(system.disk_free_bytes)} / ${fmtBytes(system.disk_total_bytes)}`:"—"}</dd></div>
      <div><dt>{t("Uptime")}</dt><dd>{system.uptime_s!=null?fmtUptime(system.uptime_s):"—"}</dd></div>
    </dl>
  </section>;
}
