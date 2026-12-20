import CompetitionLogo from "./CompetitionLogo.jsx";
import UiIcon from "../layout/UiIcon.jsx";

export default function CompetitionMatchGroup({ group, lang, children, openLeague }) {
  const c = group.competition;
  const title = lang === "fa" ? c.name_fa || c.name : c.name || c.name_en || c.name_fa;
  return <section className="mp-league">
    <button className="mp-league-title" type="button" onClick={() => openLeague(c.key)}>
      <CompetitionLogo competition={{ ...c, competition_key: c.key }} lang={lang}/>
      <strong>{title}</strong><small>{group.matches.length.toLocaleString(lang === "fa" ? "fa" : "en")}</small>
      <UiIcon name="arrow"/>
    </button>
    <div>{children}</div>
  </section>;
}
