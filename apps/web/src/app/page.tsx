import Link from "next/link";
import { Suspense } from "react";

import { Arrow } from "@/components/Arrow";
import { AlleyChart, ChartKey, ChartScaleProvider, ScaleBar } from "@/components/landing/AlleyChart";
import styles from "@/components/landing/landing.module.css";
import { ToMapLink } from "@/components/landing/ToMapLink";
import { TAGLINE } from "@/components/site";
import { inFocus, observe, observationSentence, positionsOf, type Position } from "@/lib/alley";
import { loadIcebergs, type IcebergsResult } from "@/lib/api";
import { formatCount, formatDate } from "@/lib/format";
import { summarizeScan } from "@/lib/scan";

export const dynamic = "force-dynamic";

// Only the bergs the page counts travel to the browser, which draws them on the chart.
function chartCandidates(result: IcebergsResult): Position[] | null {
  if (result.status === "error") return null;
  return inFocus(positionsOf(result.data.icebergs));
}

/** This week's survey: its date, count and observation; streams in so a slow API never holds the page. */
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
        <p className={styles.count}>
          <span className={styles.countFigure}>{count}</span>{" "}
          <span className="mono-label">{count === 1 ? "Iceberg" : "Icebergs"} off this coast</span>
        </p>
        {/* The other pages lead with the whole survey's count, so the front page names it too. */}
        <ToMapLink className={`mono-label link ${styles.whole}`}>
          {formatCount(result.data.count)} across the whole survey
        </ToMapLink>
      </div>
      <div className={styles.obs}>
        <div className="mono-label">This week&rsquo;s observation</div>
        <p>{observationSentence(obs)}</p>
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
      <div className={styles.poster} data-chart-poster data-front-text>
        <i className={styles.foldV} />
        <i className={styles.foldH} />
        <div className={styles.chartWrap} data-chart-plate>
          <AlleyChart positions={positions} />
        </div>
        {/* Stacked pages show the key under the chart; wide ones show it in the scale bar block. */}
        <ChartKey className={styles.keyStacked} />
        <div className={styles.grid}>
          {/* Left: this week. Right: what the site is. */}
          <div className={styles.left}>
            <Suspense fallback={<SurveyPending />}>
              <SurveyFigures survey={survey} />
            </Suspense>
            <div className={styles.ctas}>
              <ToMapLink className="pill-dark" preloadsMapPage>
                Explore the map <Arrow />
              </ToMapLink>
              <Link className="pill-line" href="/dashboard">
                View this week&rsquo;s report <Arrow />
              </Link>
            </div>
          </div>
          {/* The open middle column: on wide screens the chart fits its subject in here. */}
          <div className={styles.free} data-chart-free aria-hidden="true" />
          <div className={styles.right}>
            <h1 className={`display ${styles.title}`}>
              Iceberg{" "}
              <br />
              Observatory
            </h1>
            <p className={styles.sub}>{TAGLINE}</p>
            <p className={styles.background}>
              Every year, icebergs drift south from Greenland on the Labrador Current.
            </p>
            <ScaleBar />
          </div>
        </div>
      </div>
    </ChartScaleProvider>
  );
}
