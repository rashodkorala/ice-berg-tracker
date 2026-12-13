export function SiteFooter() {
  return (
    <footer className="border-t border-border">
      <div className="mx-auto grid max-w-[1600px] gap-4 px-4 py-6 text-xs leading-relaxed text-ink-light sm:grid-cols-[1fr_auto] sm:gap-10 sm:px-6">
        <p className="max-w-3xl">
          Iceberg detections generated using E.U. Copernicus Marine Service Information,{" "}
          <a className="link" href="https://doi.org/10.48670/moi-00129" target="_blank" rel="noreferrer">
            doi.org/10.48670/moi-00129
          </a>
          . Land polygons &copy; OpenStreetMap contributors, under the{" "}
          <a className="link" href="https://opendatacommons.org/licenses/odbl/" target="_blank" rel="noreferrer">
            Open Database License
          </a>
          . Basemap &copy; Esri.
        </p>
        <p className="sm:text-right">
          Built by{" "}
          <a className="link" href="https://www.rashodkorala.com" target="_blank" rel="noreferrer">
            Rashod
          </a>{" "}
          in Newfoundland.{" "}
          <a className="link" href="https://github.com/rashodkorala/ice-berg-tracker" target="_blank" rel="noreferrer">
            Source on GitHub
          </a>
        </p>
      </div>
    </footer>
  );
}
