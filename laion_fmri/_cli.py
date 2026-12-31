"""Command-line interface for laion-fmri."""

import argparse
import sys


_FILTER_ENTITIES = (
    ("ses", "BIDS session ID, e.g. ses-01 or 'averages'"),
    ("task", "BIDS task entity, e.g. images"),
    ("space", "BIDS space entity, e.g. T1w"),
    ("desc", "BIDS desc entity, e.g. singletrial"),
    ("stat", "BIDS stat entity, e.g. effect"),
    ("suffix", "BIDS suffix, e.g. statmap or events"),
    ("extension", "File extension, e.g. nii.gz or tsv"),
)

_RAW_FILTER_ENTITIES = (
    ("ses", "BIDS session ID, e.g. ses-01"),
    ("task", "BIDS task entity, e.g. images"),
    ("run", "BIDS run entity, e.g. 01"),
    ("echo", "BIDS echo entity, e.g. 1"),
    ("part", "BIDS part entity (mag or phase)"),
    ("suffix", "BIDS suffix, e.g. bold, events, sbref"),
    ("extension", "File extension, e.g. nii.gz or tsv"),
)


def main(argv=None):
    """Entry point for the laion-fmri CLI."""
    parser = argparse.ArgumentParser(
        prog="laion-fmri",
        description="LAION-fMRI dataset management tool",
    )
    subparsers = parser.add_subparsers(dest="command")

    config_parser = subparsers.add_parser(
        "config", help="Configure the data directory"
    )
    config_parser.add_argument(
        "--data-dir", required=True,
        help="Path to the data directory",
    )

    download_parser = subparsers.add_parser(
        "download", help="Download fMRI files for a subject"
    )
    download_parser.add_argument(
        "--subject", required=True,
        help="Subject ID (e.g., sub-01) or 'all'",
    )
    for entity, description in _FILTER_ENTITIES:
        download_parser.add_argument(
            f"--{entity}", nargs="+", default=None,
            help=f"{description} (one or more values).",
        )
    download_parser.add_argument(
        "--n-jobs", type=int, default=1,
        help="Number of parallel AWS CLI copy workers (default: 1).",
    )
    download_parser.add_argument(
        "--include-stimuli", action="store_true",
        help=(
            "Include the stimuli. First call walks "
            "through a Data Use Agreement form; subsequent calls "
            "reuse the cached access token."
        ),
    )
    download_parser.add_argument(
        "--include-embeddings", nargs="*", default=None, metavar="MODEL",
        help=(
            "Include stimulus embeddings. Pass with no value for "
            "all models, or one or more labels (e.g. CLIP DINOv2)."
        ),
    )
    download_parser.add_argument(
        "--include-freesurfer", action="store_true",
        help=(
            "Include the per-subject FreeSurfer recon under "
            "derivatives/freesurfer/{subject}/."
        ),
    )
    download_parser.add_argument(
        "--include-anatomical", action="store_true",
        help=(
            "Include the per-subject anatomical derivatives under "
            "derivatives/anatomical/{subject}/ses-PrismaAnat/anat/."
        ),
    )
    download_parser.add_argument(
        "--include-raw", action="store_true",
        help=(
            "Include the raw BIDS tree under sub-XX/ (multi-echo "
            "BOLD, sbref, events, fieldmaps, raw MEGRE)."
        ),
    )
    download_parser.add_argument(
        "--include-localizers", action="store_true",
        help="Include the localizer derivatives (contrast and effect maps).",
    )
    download_parser.add_argument(
        "--include-retinotopy", action="store_true",
        help="Include the pRF parameter maps.",
    )

    info_parser = subparsers.add_parser(
        "info", help="Show dataset information"
    )
    info_parser.add_argument(
        "--subject", default=None,
        help="Show info for a specific subject",
    )

    subparsers.add_parser(
        "download-stimuli",
        help=(
            "Download the stimuli (dataset-wide, "
            "subject-independent). First call walks through the Data "
            "Use Agreement; subsequent calls reuse the cached "
            "access token."
        ),
    )

    embeddings_parser = subparsers.add_parser(
        "download-embeddings",
        help=(
            "Download stimulus embeddings (public, no DUA). "
            "Default downloads all four model files."
        ),
    )
    embeddings_parser.add_argument(
        "--model", nargs="+", default=None, metavar="MODEL",
        help="Subset of models to fetch (e.g. CLIP DINOv2).",
    )
    embeddings_parser.add_argument(
        "--n-jobs", type=int, default=1,
        help="Number of parallel AWS CLI copy workers (default: 1).",
    )

    subparsers.add_parser(
        "download-segmentations",
        help=(
            "Download per-stimulus object-segmentation masks "
            "(public, no DUA, ~68 MB)."
        ),
    )

    subparsers.add_parser(
        "download-captions",
        help="Download per-stimulus captions (public, no DUA).",
    )

    subparsers.add_parser(
        "download-labels",
        help=(
            "Download per-stimulus labels and the label dictionary "
            "(public, no DUA, ~16 MB)."
        ),
    )

    subparsers.add_parser(
        "download-extended-metadata",
        help=(
            "Download the extended stimulus metadata: how often each image "
            "was really shown, its duplicates and its original name "
            "(~2 MB). download-stimuli fetches it too."
        ),
    )

    download_raw_parser = subparsers.add_parser(
        "download-raw",
        help=(
            "Download raw BIDS files for a subject: multi-echo BOLD, "
            "sbref, per-run events.tsv, fieldmaps, and raw MEGRE. "
            "Does NOT touch derivative trees."
        ),
    )
    download_raw_parser.add_argument(
        "--subject", required=True,
        help="Subject ID (e.g., sub-01) or 'all'",
    )
    for entity, description in _RAW_FILTER_ENTITIES:
        download_raw_parser.add_argument(
            f"--{entity}", nargs="+", default=None,
            help=f"{description} (one or more values).",
        )
    download_raw_parser.add_argument(
        "--n-jobs", type=int, default=1,
        help="Number of parallel AWS CLI copy workers (default: 1).",
    )

    mapping_parser = subparsers.add_parser(
        "download-mapping",
        help=(
            "Download the precision-mapping dataset for a subject: pRF "
            "maps, localizer maps, ROIs and the aperture libraries."
        ),
    )
    mapping_parser.add_argument(
        "--subject", required=True,
        help=(
            "Subject ID (e.g., sub-04) or 'all' (every subject of the "
            "precision-mapping dataset)"
        ),
    )
    for entity, description in (
        ("ses", "Session filter; per-session files only"),
        ("task", "Task filter"),
        ("space", "Space filter"),
    ):
        mapping_parser.add_argument(
            f"--{entity}", nargs="+", default=None,
            help=f"{description} (one or more values).",
        )
    for flag, description in (
        ("anatomical", "the anatomical derivatives"),
        ("freesurfer", "the FreeSurfer reconstruction"),
        ("preproc", "the preprocessed BOLD, design matrices and frame tables"),
        ("raw", "the raw precision-mapping sessions and ses-PrismaAnat"),
    ):
        mapping_parser.add_argument(
            f"--include-{flag}", action="store_true",
            help=f"Include {description}.",
        )
    mapping_parser.add_argument(
        "--n-jobs", type=int, default=1,
        help="Number of parallel AWS CLI copy workers (default: 1).",
    )

    subparsers.add_parser(
        "request-access",
        help=(
            "Walk through the LAION-fMRI Data Use Agreement form and "
            "cache the resulting stimulus-access token."
        ),
    )

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return

    try:
        if args.command == "config":
            _handle_config(args)
        elif args.command == "download":
            _handle_download(args)
        elif args.command == "info":
            _handle_info(args)
        elif args.command == "download-stimuli":
            _handle_download_stimuli(args)
        elif args.command == "download-embeddings":
            _handle_download_embeddings(args)
        elif args.command == "download-segmentations":
            _handle_download_segmentations(args)
        elif args.command == "download-captions":
            _handle_download_captions(args)
        elif args.command == "download-labels":
            _handle_download_labels(args)
        elif args.command == "download-extended-metadata":
            _handle_download_extended_metadata(args)
        elif args.command == "download-raw":
            _handle_download_raw(args)
        elif args.command == "download-mapping":
            _handle_download_mapping(args)
        elif args.command == "request-access":
            _handle_request_access(args)
    except Exception as exc:
        from laion_fmri._errors import (
            AwsCliNotInstalledError,
            BucketNotReachableError,
            NoMatchingDataError,
        )
        if isinstance(exc, (
            NoMatchingDataError,
            BucketNotReachableError,
            AwsCliNotInstalledError,
        )):
            print(f"laion-fmri: {exc}", file=sys.stderr)
            sys.exit(1)
        raise


def _handle_config(args):
    """Handle the config subcommand."""
    from laion_fmri.config import dataset_initialize
    dataset_initialize(args.data_dir)
    print(f"Data directory set to: {args.data_dir}")


def _handle_download(args):
    """Handle the download subcommand."""
    from laion_fmri.download import download
    if args.include_embeddings is None:
        include_embeddings = False
    elif args.include_embeddings == []:
        include_embeddings = True
    else:
        include_embeddings = args.include_embeddings
    download(
        subject=args.subject,
        ses=args.ses,
        task=args.task,
        space=args.space,
        desc=args.desc,
        stat=args.stat,
        suffix=args.suffix,
        extension=args.extension,
        n_jobs=args.n_jobs,
        include_stimuli=args.include_stimuli,
        include_embeddings=include_embeddings,
        include_freesurfer=args.include_freesurfer,
        include_anatomical=args.include_anatomical,
        include_raw=args.include_raw,
        include_localizers=args.include_localizers,
        include_retinotopy=args.include_retinotopy,
    )


def _handle_info(args):
    """Handle the info subcommand."""
    from laion_fmri.discovery import describe
    describe()


def _handle_download_stimuli(args):
    """Handle the download-stimuli subcommand (stimuli only, no fMRI)."""
    from laion_fmri.download import download_stimuli
    download_stimuli()


def _handle_download_embeddings(args):
    """Handle the download-embeddings subcommand."""
    from laion_fmri.download import download_embeddings
    models = args.model if args.model else "all"
    download_embeddings(models=models, n_jobs=args.n_jobs)


def _handle_download_segmentations(args):
    """Handle the download-segmentations subcommand."""
    from laion_fmri.download import download_segmentations
    download_segmentations()


def _handle_download_captions(args):
    """Handle the download-captions subcommand."""
    from laion_fmri.download import download_captions
    download_captions()


def _handle_download_labels(args):
    """Handle the download-labels subcommand."""
    from laion_fmri.download import download_labels
    download_labels()


def _handle_download_extended_metadata(args):
    """Handle the download-extended-metadata subcommand."""
    from laion_fmri.download import download_extended_metadata
    download_extended_metadata()


def _handle_download_raw(args):
    """Handle the download-raw subcommand."""
    from laion_fmri.download import download_raw
    download_raw(
        subject=args.subject,
        ses=args.ses,
        task=args.task,
        run=args.run,
        echo=args.echo,
        part=args.part,
        suffix=args.suffix,
        extension=args.extension,
        n_jobs=args.n_jobs,
    )


def _handle_download_mapping(args):
    """Handle the download-mapping subcommand."""
    from laion_fmri.download import download_mapping
    download_mapping(
        subject=args.subject,
        ses=args.ses,
        task=args.task,
        space=args.space,
        include_anatomical=args.include_anatomical,
        include_freesurfer=args.include_freesurfer,
        include_preproc=args.include_preproc,
        include_raw=args.include_raw,
        n_jobs=args.n_jobs,
    )


def _handle_request_access(args):
    """Walk the user through the Data Use Agreement form."""
    from laion_fmri.download import request_stimulus_access
    request_stimulus_access()


if __name__ == "__main__":
    sys.exit(main())
