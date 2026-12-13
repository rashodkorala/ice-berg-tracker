import Link from "next/link";
import { Suspense } from "react";

import { Arrow } from "@/components/Arrow";
import { AlleyChart, ChartScaleProvider, ScaleBar } from "@/components/landing/AlleyChart";
import styles from "@/components/landing/landing.module.css";
import { TAGLINE } from "@/components/site";
import { observe, observationSentence, positionsOf, townName, type Position } from "@/lib/alley";
import { loadIcebergs, type IcebergsResult } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { summarizeScan } from "@/lib/scan";

export const dynamic = "force-dynamic";

const INSTRUMENT = [
  ["Satellite", "Sentinel-1"],
  ["Imaging method", "Synthetic aperture radar"],
  ["Data provider", "Copernicus Marine"],
  ["Observation area", "Northwest Atlantic"],
  ["Survey frequency", "Weekly"],
];

const SAMPLES = [
  { href: "/map", img: "/img/s1.png", label: "Iceberg map" },
  { href: "/dashboard", img: "/img/s2.png", label: "Weekly report" },
  { href: "/classify", img: "/img/s3.png", label: "Iceberg or ship" },
];

// Only positions that could be on the chart travel to the browser, which projects them. The box
// is comfortably larger than the chart's frame (46° to 57° N, 72° to 40° W at its corners).
function chartCandidates(result: IcebergsResult): Position[] | null {
  if (result.status === "error") return null;
  return positionsOf(result.data.icebergs).filter((p) => p.lat > 40 && p.lat < 64 && p.lon > -80 && p.lon < -30);
}

/** The survey's date, count and observation; streams in so a slow API never holds the page. */
async function SurveyFigures({ survey }: { survey: Promise<IcebergsResult> }) {
  const result = await survey;
  if (result.status === "error") {
    return (
      <>
        <div className={`tag ${styles.surveyTag}`}>Latest survey · unavailable</div>
        <div className={styles.obs}>
          <div className="mono-label">This week&rsquo;s observation</div>
          <p role="status">
            This week&rsquo;s survey could not be loaded: the data server did not answer. It can take a
            minute to wake up.{" "}
            <Link href="/" className="link">
              Try again
            </Link>
          </p>
        </div>
      </>
    );
  }

  const scan = summarizeScan(result.data);
  const scanDate = scan.scanEnding ?? scan.latestSeen;
  const obs = observe(positionsOf(result.data.icebergs));
  const count = obs.kind === "detections" ? obs.count : 0;
  return (
    <>
      <div className={`tag ${styles.surveyTag}`}>Latest survey · {scanDate ? formatDate(scanDate) : "no date"}</div>
      <div className={styles.count}>
        {String(count).padStart(2, "0")} {count === 1 ? "iceberg" : "icebergs"} detected
      </div>
      <div className={styles.obs}>
        <div className="mono-label">This week&rsquo;s observation</div>
        <p>{observationSentence(obs)}</p>
        {obs.kind === "detections" && (
          <dl className={styles.metrics}>
            <div>
              <dt>{obs.southernmostLat.toFixed(2)}° N</dt>
              <dd>Southernmost detection</dd>
            </div>
            <div>
              <dt>{Math.round(obs.nearest.km)} km</dt>
              <dd>Nearest to a town · {townName(obs.nearest.town)}</dd>
            </div>
          </dl>
        )}
      </div>
    </>
  );
}

function SurveyPending() {
  return (
    <>
      <div className={`tag ${styles.surveyTag}`}>Latest survey · loading</div>
      <div className={styles.obs}>
        <div className="mono-label">This week&rsquo;s observation</div>
        <p role="status">Reading this week&rsquo;s survey.</p>
      </div>
    </>
  );
}

export default function HomePage() {
  const survey = loadIcebergs();
  const positions = survey.then(chartCandidates);

  return (
    <ChartScaleProvider>
      <div className={styles.poster}>
        <i className={styles.foldV} />
        <i className={styles.foldH} />
        <div className={styles.chartWrap}>
          <AlleyChart positions={positions} />
        </div>
        <div className={styles.grid}>
          <div className={styles.left}>
            <p className={styles.intro}>
              Every year, icebergs drift south from Greenland on the Labrador Current. Each week,
              satellite radar maps where they are along the coast of Newfoundland and Labrador.
            </p>
            <div className={styles.ctas}>
              <Link className="pill-dark" href="/map">
                Explore the atlas <Arrow />
              </Link>
              <Link className="pill-line" href="/dashboard">
                View this week&rsquo;s report <Arrow />
              </Link>
            </div>
            <dl className={`${styles.instrument} mono-label`}>
              {INSTRUMENT.map(([term, value]) => (
                <div key={term}>
                  <dt>{term}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <nav className={styles.samples} aria-label="Pages">
              {SAMPLES.map((s, i) => (
                <Link key={s.href} className={styles.sample} href={s.href}>
                  {/* Dithered prints shown at their own pixels: next/image would resample them. */}
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={s.img} alt="" width={420} height={280} />
                  <div className="mono-label">
                    <span>{String(i + 1).padStart(2, "0")}.</span>
                    <span>{s.label}</span>
                  </div>
                </Link>
              ))}
            </nav>
          </div>

          <div className={styles.right}>
            <h1 className={`display ${styles.title}`}>
              Iceberg
              <br />
              Alley
            </h1>
            <p className={styles.sub}>{TAGLINE}</p>
            <Suspense fallback={<SurveyPending />}>
              <SurveyFigures survey={survey} />
            </Suspense>
            <ScaleBar />
          </div>
        </div>
      </div>
    </ChartScaleProvider>
  );
}
