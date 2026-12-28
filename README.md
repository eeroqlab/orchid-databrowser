# orchid-databrowser

The Orchid Data Browser: a web page on your own machine for finding saved runs and plotting them.

It reads the run folders that [orchid](https://github.com/eeroqlab/orchid) writes, stored with
[zarro](https://github.com/eeroqlab/zarro). It doesn't need orchid itself, so it also runs on a computer that only
has the data. Any program that writes [the same folders](docs/data-format.md) can use it.

- **Browse:** runs by day and fridge, with thumbnails, filters, stars and each run's details.
- **Plot:** lines, line cuts, multi-line plots and heatmaps of runs of any number of axes; smoothing, background,
  derivative and other steps; measurements; the events of a monitor. A run that is still going updates as it is written.
- **Copy Python:** the code that gives the arrays you see.

## Install

```bash
pip install git+https://github.com/eeroqlab/orchid-databrowser.git
```

## Use

```bash
orchid-databrowser ~/data
```

The page opens at `http://127.0.0.1:8055`. `~/data` is a data root, laid out as `<date>/<fridge>/<run_id>/`; the page
remembers it, so next time `orchid-databrowser` alone is enough. `orchid-data` is the same command under its older name.

Stars and the list of roots are kept in `~/.orchid/databrowser/`. A run's thumbnail and its Plot page are kept in
`.orchid/` inside the run's folder. Nothing else in a run is ever written.

## Documentation

- [docs/guide.md](docs/guide.md): both pages, the processing functions, options and files.
- [docs/data-format.md](docs/data-format.md): what a run folder holds, and how to write one without orchid.
- [docs/events-design.md](docs/events-design.md): how a monitor's events are drawn on the plots, and how to do the same in orchid's live viewer.

## Develop

```bash
pip install -e ".[test]"
pytest
```

The tests write their own demo runs into a temporary folder. The page tests drive headless Chrome and are skipped
where Chrome isn't installed.

The code came from orchid's `src/orchid/databrowser` at commit `cc58d90`; its earlier history is there. Comments
such as "polish-04 L1" refer to the design notes, which are not in this repository.
