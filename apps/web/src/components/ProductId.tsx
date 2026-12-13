import { Fragment } from "react";

const PRODUCT_ID = "SEAICE_ARC_SEAICE_L4_NRT_OBSERVATIONS_011_007";

/** The Copernicus product's ID, linked to its DOI, free to wrap after each underscore. */
export function ProductId() {
  return (
    <a className="link" href="https://doi.org/10.48670/moi-00129" target="_blank" rel="noreferrer">
      {PRODUCT_ID.split("_").map((part, i) => (
        <Fragment key={i}>
          {i > 0 && (
            <>
              _<wbr />
            </>
          )}
          {part}
        </Fragment>
      ))}
    </a>
  );
}
