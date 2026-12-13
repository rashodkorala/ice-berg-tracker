import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { LearningCurves } from "@/components/classify/LearningCurves";
import { fetchModelCard } from "@/lib/api";
import type { Confusion, CvScore, ModelCard, VariantResult } from "@/lib/types";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Iceberg or ship",
};

const link = "link";

function pm(mean: number, std: number, digits: number) {
  return `${mean.toFixed(digits)} ± ${std.toFixed(digits)}`;
}

function percent(mean: number, std: number) {
  return `${(mean * 100).toFixed(1)} ± ${(std * 100).toFixed(1)}%`;
}

function median(values: number[]) {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-12">
      <h2 className="section-title">{title}</h2>
      <div className="mt-4 space-y-4 text-[16px] leading-relaxed text-char">{children}</div>
    </section>
  );
}

const NUM = "whitespace-nowrap py-2.5 pr-4 text-char last:pr-0 sm:pr-6";
const NUM_HEAD = "mono-label whitespace-nowrap pb-2 pr-4 font-normal text-muted last:pr-0 sm:pr-6";

function ScoreCells({ score, className = "" }: { score: CvScore; className?: string }) {
  return (
    <>
      <td className={`${NUM} ${className}`}>{pm(score.log_loss_mean, score.log_loss_std, 3)}</td>
      <td className={`${NUM} ${className}`}>{percent(score.accuracy_mean, score.accuracy_std)}</td>
    </>
  );
}

function ScoreHead({ first }: { first: string }) {
  return (
    <thead>
      <tr className="border-b-[1.5px] border-char text-left">
        <th className="mono-label pb-2 pr-4 font-normal text-muted sm:pr-6">{first}</th>
        <th className={NUM_HEAD}>Log loss</th>
        <th className={NUM_HEAD}>Accuracy</th>
      </tr>
    </thead>
  );
}

function ConfusionTable({ confusion }: { confusion: Confusion }) {
  const ships = confusion.ship_as_ship + confusion.ship_as_iceberg;
  const bergs = confusion.iceberg_as_ship + confusion.iceberg_as_iceberg;
  const cell = (n: number, of: number, right: boolean) => (
    <td className={`px-4 py-3 text-right ${right ? "bg-paper-2" : ""}`}>
      <div className={`font-mono text-xl font-semibold ${right ? "text-ink" : "text-char"}`}>{n.toLocaleString("en-GB")}</div>
      <div className="text-xs text-muted">{((n / of) * 100).toFixed(1)}% of {of}</div>
    </td>
  );
  return (
    <div className="overflow-x-auto">
      <table className="text-sm tabular-nums">
        <thead>
          <tr className="border-b-[1.5px] border-char">
            <th className="pb-2 pr-4" />
            <th className="mono-label px-4 pb-2 text-right font-normal text-muted">Called ship</th>
            <th className="mono-label px-4 pb-2 text-right font-normal text-muted">Called iceberg</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          <tr>
            <th className="mono-label py-3 pr-4 text-left font-normal text-muted">Ship</th>
            {cell(confusion.ship_as_ship, ships, true)}
            {cell(confusion.ship_as_iceberg, ships, false)}
          </tr>
          <tr>
            <th className="mono-label py-3 pr-4 text-left font-normal text-muted">Iceberg</th>
            {cell(confusion.iceberg_as_ship, bergs, false)}
            {cell(confusion.iceberg_as_iceberg, bergs, true)}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Results({ card, chosen }: { card: ModelCard; chosen: VariantResult }) {
  const ships = card.n_chips - card.n_icebergs;
  const mistakes = card.confusion.ship_as_iceberg + card.confusion.iceberg_as_ship;
  return (
    <>
      <dl className="mt-10 grid grid-cols-1 gap-6 sm:grid-cols-3">
        {[
          { label: "Accuracy", value: percent(chosen.accuracy_mean, chosen.accuracy_std) },
          { label: "Log loss", value: pm(chosen.log_loss_mean, chosen.log_loss_std, 3) },
          { label: "Labelled chips", value: card.n_chips.toLocaleString() },
        ].map(({ label, value }) => (
          <div key={label} className="border-t-[1.5px] border-char pt-3">
            <dt className="mono-label text-muted">{label}</dt>
            <dd className="mt-2 font-mono text-[24px] font-semibold tabular-nums text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 text-xs leading-relaxed text-muted">
        Mean ± standard deviation over {card.n_folds} cross-validation folds, for the chosen
        model. Every score on this page comes from chips the model did not train on. The chosen
        model was picked by these same scores, so its numbers are a little optimistic.
      </p>

      <Section title="The data">
        <p>
          The chips come from the{" "}
          <a
            className={link}
            href="https://www.kaggle.com/competitions/statoil-iceberg-classifier-challenge"
            target="_blank"
            rel="noreferrer"
          >
            Statoil/C-CORE Iceberg Classifier Challenge
          </a>{" "}
          on Kaggle: {card.n_chips.toLocaleString()} labelled 75 by 75 pixel cut-outs of
          Sentinel-1 radar images, {ships.toLocaleString()} ships and{" "}
          {card.n_icebergs.toLocaleString()} icebergs. Each chip has two channels in decibels:
          HH (sent and received horizontally) and HV (sent horizontally, received vertically).
        </p>
        <p>
          The competition&rsquo;s rules allow non-commercial use of the chips but not
          publishing them, so this page shows no chips, only numbers.
        </p>
      </Section>

      <Section title="How it was scored">
        <p>
          The chips are split into {card.n_folds} groups with the same share of icebergs. Each
          model trains on {card.n_folds - 1} groups and is scored on the one left out,{" "}
          {card.n_folds} times over, so every chip is scored exactly once by a model that never
          saw it.
        </p>
        <p>
          <strong className="text-char">Log loss</strong> rewards being right and confident and
          punishes being wrong and confident. Always answering 50/50 scores 0.693; lower is
          better. <strong className="text-char">Accuracy</strong> counts how often the more
          likely answer is right.
        </p>
        <p>
          Everything the model learns from is taken from the training groups only: the
          brightness scaling for each channel, and the 15% slice of training chips used to
          decide when to stop training.
        </p>
      </Section>

      <Section title="Against the baselines">
        <p>
          Two simple models set the bar. The first ignores the chip and always answers with the
          training groups&rsquo; share of icebergs: the score of a model that learned nothing.
          The second is a logistic regression on six numbers per chip: the brightest pixel and
          the average of HH, HV and HH minus HV.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular-nums">
            <ScoreHead first="Model" />
            <tbody className="divide-y divide-rule">
              <tr>
                <td className="py-2.5 pr-4 text-char sm:pr-6">Always the iceberg share</td>
                <ScoreCells score={card.baselines.prior} />
              </tr>
              <tr>
                <td className="py-2.5 pr-4 text-char sm:pr-6">Logistic regression, 6 numbers</td>
                <ScoreCells score={card.baselines.logistic} />
              </tr>
              <tr className="bg-paper-2">
                <td className="py-2.5 pr-4 font-semibold text-char sm:pr-6">The CNN</td>
                <ScoreCells score={chosen} />
              </tr>
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="What was tried">
        <p>
          The model is a small convolutional neural network: {chosen.blocks} blocks that each
          look at 3 by 3 pixel patches and halve the image, then two dense layers. Every variant
          was scored on the same {card.n_folds} folds.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular-nums">
            <thead>
              <tr className="border-b-[1.5px] border-char text-left">
                <th className="mono-label pb-2 pr-6 font-normal text-muted">Variant</th>
                <th className={`${NUM_HEAD} hidden sm:table-cell`}>Log loss</th>
                <th className={`${NUM_HEAD} hidden sm:table-cell`}>Accuracy</th>
                <th className={`${NUM_HEAD} hidden sm:table-cell`}>Stopped at</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {card.variants.map((v) => (
                <tr key={v.name} className={v.name === card.chosen_variant ? "bg-paper-2" : ""}>
                  <td className="py-2.5 pr-0 text-char sm:pr-6">
                    {v.label}
                    {v.name === card.chosen_variant && (
                      <span className="tag ml-2 whitespace-nowrap px-2 py-0.5 text-[10px]">Chosen</span>
                    )}
                    <div className="mt-1 text-xs text-muted sm:hidden">
                      Log loss {pm(v.log_loss_mean, v.log_loss_std, 3)} · accuracy{" "}
                      {percent(v.accuracy_mean, v.accuracy_std)} · stopped at epoch{" "}
                      {median(v.best_epochs)}
                    </div>
                  </td>
                  <ScoreCells score={v} className="hidden sm:table-cell" />
                  <td className="hidden whitespace-nowrap py-2.5 text-muted sm:table-cell">
                    epoch {median(v.best_epochs)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs">
          &ldquo;Stopped at&rdquo; is the median, over folds, of the epoch whose weights were
          kept.
        </p>
        <VariantsCommentary />
      </Section>

      <Section title="Where it goes wrong">
        <p>
          Every chip, scored by the fold model that did not train on it, at a 50% threshold.
          The model gets {mistakes} of {card.n_chips.toLocaleString()} wrong.
        </p>
        <ConfusionTable confusion={card.confusion} />
      </Section>

      <Section title="Learning curves">
        <p>
          Loss after each pass over the training chips, for each fold. Training stops once the
          held-back chips have not improved for 12 epochs, and the weights from the best epoch
          are kept. The training loss is measured while dropout and the random flips are
          switched on, which makes the task harder on purpose, so it can sit above the
          held-back loss.
        </p>
        <LearningCurves curves={card.learning_curves} bestEpochs={chosen.best_epochs} />
      </Section>

      <AngleSection />

      <Section title="How it is served">
        <p>
          The served model is the chosen variant trained once more with the same recipe on all{" "}
          {card.n_chips.toLocaleString()} chips: 85% to learn from, and 15% held back to decide
          when to stop. PyTorch is too large for
          the site&rsquo;s free 512 MB server, so the model is exported to ONNX (
          {(card.onnx_bytes / 1e6).toFixed(1)} MB, with the brightness scaling inside the file)
          and run by the FastAPI backend with ONNX Runtime. On 20 chips the exported model
          matches PyTorch to within 1e-5.
        </p>
        <p className="text-xs">
          Model <code>{card.model_version}</code>, trained {card.trained_at}.
        </p>
      </Section>
    </>
  );
}

function VariantsCommentary() {
  return (
    <ul className="list-disc space-y-2 pl-6">
      <li>
        Going from 3 blocks without dropout to 4 blocks with dropout made the largest
        difference, and made the scores steadier from fold to fold.
      </li>
      <li>
        Flips and rotations alone did not lower the log loss, but the model kept improving for
        longer before it began to memorise its training chips (see &ldquo;Stopped at&rdquo;).
      </li>
      <li>
        Averaging each prediction over the 8 flipped and rotated views of a chip helped most
        reliably. It reuses the same trained weights, so the comparison is exact: it lowered the
        log loss on 9 of the 10 folds it was tried on.
      </li>
      <li>
        The HH minus HV channel lowered the average but helped on only 3 of the 5 folds, so it
        may be luck.
      </li>
      <li>
        All the 4-block rows differ by less than the spread between folds. The chosen model has
        the lowest average log loss and the smallest spread, not a clear win.
      </li>
    </ul>
  );
}

function AngleSection() {
  return (
    <Section title="Why the incidence angle is left out">
      <p>
        Each chip also comes with the radar&rsquo;s incidence angle. 133 chips have no angle
        recorded, and every one of them is a ship. A model that sees the angle can score points
        just by noticing it is missing.
      </p>
      <p>
        In an earlier single-split experiment, adding the angle raised accuracy from 70% to 76%.
        On the chips that do have an angle, the gain was 73% to 74.3%, about 4 chips in 300. The
        jump came from the missing values, a shortcut that real Sentinel-1 chips never offer:
        every real scene has an angle. So the model does not use it.
      </p>
    </Section>
  );
}

export default async function ClassifyPage() {
  let card: ModelCard | null = null;
  try {
    card = await fetchModelCard();
  } catch {
    // render the write-up without results
  }
  const chosen = card?.variants.find((v) => v.name === card.chosen_variant);

  return (
    <div className="mx-auto w-full max-w-3xl px-[18px] pb-16 pt-4 min-[761px]:px-10 min-[761px]:pt-8">
      <h1 className="page-title">Iceberg or ship?</h1>
      <p className="mt-6 text-[19px] leading-relaxed text-char">
        On a radar image of the sea, an iceberg and a ship both show up as a bright speck. This
        page is about a small neural network that looks at a 75 by 75 pixel radar chip and says
        which one it is, and about how far to trust it.
      </p>

      <aside className="mt-8 rounded-[6px] border-[1.5px] border-char p-5">
        <h2 className="mono-label text-char">It does not classify the icebergs on the map</h2>
        <p className="mt-2 text-[15px] leading-relaxed text-char">
          Copernicus publishes each detection as a point with a position, a size and a few
          brightness numbers, not as an image, so there is nothing for this model to look at.
          Running it on live detections would mean downloading the Sentinel-1 scenes and
          cutting a chip around each detection: a separate, much larger project.
        </p>
      </aside>

      {card && chosen ? (
        <Results card={card} chosen={chosen} />
      ) : (
        <p role="status" className="mt-10 border-t-[1.5px] border-char pt-4 text-[15px] leading-relaxed text-char">
          The model&rsquo;s results could not be loaded: the data server did not answer. It
          sleeps when idle and can take a minute to wake up.{" "}
          <Link href="/classify" className="link">
            Try again
          </Link>
        </p>
      )}

      <Section title="What&rsquo;s next">
        <p>
          A demo you can try needs chips that may be shown. The plan is to cut them from
          Copernicus Sentinel-1 scenes, which are free to redistribute, around icebergs the
          tracker already detects and around ships&rsquo; AIS positions. That is also an honest
          test of whether the model works on newer data; expect accuracy to drop if the imaging
          mode or processing differs from the competition chips.
        </p>
      </Section>
    </div>
  );
}
