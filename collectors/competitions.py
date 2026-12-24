from sportsdataverse.basketball.fiba_hub import (
    fiba_gdap_editions
)


def get_competition_editions(
    family_id: int,
    season: int
):
    return fiba_gdap_editions(
        family_id=family_id,
        season=season,
        return_as_pandas=True
    )


def get_competition_id(
    family_id: int,
    season: int
) -> int:

    editions = get_competition_editions(
        family_id,
        season
    )

    if len(editions) != 1:
        raise ValueError(
            f"Expected one edition, found {len(editions)}"
        )

    return int(editions.iloc[0]["competition_id"])

import pandas as pd
import time

from sportsdataverse.basketball.fiba_hub import (
    fiba_gdap_gateway_competition_ids,
    fiba_gdap_competition
)

from config import METADATA_DIR, REQUEST_DELAY


def discover_competitions(
    start_date: str,
    end_date: str
) -> list[int]:

    df = fiba_gdap_gateway_competition_ids(
        start_date=start_date,
        end_date=end_date,
        return_as_pandas=True
    )

    return (
        df["competition_id"]
        .dropna()
        .astype(int)
        .drop_duplicates()
        .tolist()
    )


def get_competition_metadata(
    competition_id: int,
    overwrite: bool = False
) -> pd.DataFrame:

    folder = METADATA_DIR / str(competition_id)
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / "competition.csv"

    if path.exists() and not overwrite:
        print(f"[SKIP] Competition {competition_id}")
        return pd.read_csv(path)

    df = fiba_gdap_competition(
        comp=competition_id,
        return_as_pandas=True
    )

    if df.empty:
        raise ValueError("Empty competition metadata")

    temp_path = path.with_suffix(".tmp")

    df.to_csv(
        temp_path,
        index=False,
        encoding="utf-8-sig"
    )

    temp_path.replace(path)

    print(f"[OK] Competition {competition_id}")

    return df


def build_competition_catalog(
    start_date: str,
    end_date: str
) -> pd.DataFrame:

    competition_ids = discover_competitions(
        start_date,
        end_date
    )

    print(f"Competitions found: {len(competition_ids)}")

    tables = []

    for index, competition_id in enumerate(
        competition_ids,
        start=1
    ):

        print(
            f"[{index}/{len(competition_ids)}] "
            f"{competition_id}"
        )

        try:
            df = get_competition_metadata(
                competition_id
            )

            tables.append(df)

        except Exception as error:
            print(f"[ERROR] {error}")

        time.sleep(REQUEST_DELAY)

    if not tables:
        return pd.DataFrame()

    catalog = pd.concat(
        tables,
        ignore_index=True
    )

    catalog = catalog.drop_duplicates(
        subset="competition_id"
    )

    path = (
        METADATA_DIR
        / f"competitions_{start_date}_{end_date}.csv"
    )

    catalog.to_csv(
        path,
        index=False,
        encoding="utf-8-sig"
    )

    print(f"Catalog saved: {path}")

    return catalog
