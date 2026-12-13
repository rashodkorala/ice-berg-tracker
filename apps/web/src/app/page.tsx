import Link from "next/link";
import { Suspense } from "react";

import { Arrow } from "@/components/Arrow";
import { AlleyChart, ChartKey, ChartScaleProvider, ScaleBar } from "@/components/landing/AlleyChart";
import styles from "@/components/landing/landing.module.css";
import { TAGLINE } from "@/components/site";
import { inFocus, observe, observationSentence, positionsOf, townName, type Position } from "@/lib/alley";
import { loadIcebergs, type IcebergsResult } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { summarizeScan } from "@/lib/scan";

export const dynamic = "force-dynamic";

// Only the bergs the page counts travel to the browser, which draws them on the chart.
function chartCandidates(result: IcebergsResult): Position[] | null {
  if (result.status === "error") return null;
  return inFocus(positionsOf(result.data.icebergs));
}

/** The survey's date, count and observation; streams in so a slow API never holds the page. */
async function SurveyFigures({ survey }: { survey: Promise<IcebergsResult> }) {
  const result = await survey;
  if (result.status === "error") {
    return (
      <>
        <div className={styles.status}>
          <div className="tag">Latest survey · unavailable</div>
        </div>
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
      <div className={styles.status}>
        <div className="tag">Latest survey · {scanDate ? formatDate(scanDate) : "no date"}</div>
        <div className={styles.count}>
          {String(count).padStart(2, "0")} {count === 1 ? "iceberg" : "icebergs"} detected
        </div>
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
      <div className={styles.status}>
        <div className="tag">Latest survey · loading</div>
      </div>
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
      <div className={styles.poster} data-chart-poster>
        <i className={styles.foldV} />
        <i className={styles.foldH} />
        <div className={styles.chartWrap}>
          <AlleyChart positions={positions} />
        </div>
        {/* Stacked pages show the key under the chart; wide ones show it in the scale bar block. */}
        <ChartKey className={styles.keyStacked} />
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
          </div>
          {/* The open middle column: on wide screens the chart fits its subject in here. */}
          <div className={styles.free} data-chart-free aria-hidden="true" />
          <div className={styles.right}>
            <h1 className={`display ${styles.title}`}>
              Iceberg
              <br />
              Observatory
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
