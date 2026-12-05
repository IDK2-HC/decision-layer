"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { LoadingState } from "@/components/loading-indicator";
import { RequestError } from "@/components/request-error";
import { MethodHandoff } from "@/features/methods/method-handoff";
import { useApi } from "@/lib/hooks";
import { useT } from "@/lib/i18n";
import s from "@/features/methods/tool-workspace.module.css";

export function NewMethod() {
  const t = useT();
  const { data, error, reload } = useApi<{ create: boolean }>("/methods:capabilities");
  const [kind, setKind] = useState<"skill" | undefined>();
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("kind") === "skill") setKind("skill");
  }, []);
  return <div className={s.page}>
    <Link className={s.back} href="/methods"><ArrowLeft size={15} />{t("Methods")}</Link>
    <div className={s.header}><h1>{t(kind ? "New Skill" : "New Method")}</h1></div>
    {error ? <RequestError title={t("Could not load Method permissions.")} error={error} retry={reload} />
      : !data ? <LoadingState />
      : data.create ? <MethodHandoff kind={kind} />
      : <p className={s.notice}>{t("You do not have permission to create a Method here.")}</p>}
  </div>;
}
