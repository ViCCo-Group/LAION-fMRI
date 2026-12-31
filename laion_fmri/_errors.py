"""Custom exception classes for the laion_fmri package."""

import subprocess


class DataDirNotSetError(Exception):
    """Raised when data directory has not been configured."""


class DataNotFoundError(FileNotFoundError):
    """Raised when requested data is absent from the source or local tree."""


class DataNotDownloadedError(DataNotFoundError):
    """Raised when requested data has not been downloaded."""


class NoMatchingDataError(DataNotFoundError):
    """Raised when a download request matches no source objects."""


class SubjectNotFoundError(ValueError):
    """Raised when an invalid subject ID is provided."""


class StimuliNotDownloadedError(FileNotFoundError):
    """Raised when stimulus data is requested but not downloaded."""


class MetadataOutdatedError(StimuliNotDownloadedError):
    """Raised when an option needs the extended metadata file and it is missing
    or does not fit the stimulus table."""


class LicenseNotAcceptedError(RuntimeError):
    """Raised when the dataset license has not been accepted."""


class AwsCliNotInstalledError(RuntimeError):
    """Raised when the ``awscli`` package is not installed.

    The package reaches S3 through the AWS CLI's Python module in the
    current environment; without it no listing or download can run.
    """

    def __init__(self, message=None):
        super().__init__(message or (
            "LAION-fMRI requires the Python package 'awscli' for S3 "
            "access, but it is not installed in the current environment. "
            "Install it with: python -m pip install awscli"
        ))


class BucketNotReachableError(subprocess.CalledProcessError):
    """Raised when the AWS CLI cannot reach the S3 bucket.

    No connection, a proxy that refuses, a timeout. A
    ``CalledProcessError``, so code that handles failed AWS CLI calls
    keeps working; the message leaves out the internal command line.
    """

    def __str__(self):
        lines = [line for line in (self.stderr or "").splitlines()
                 if line.strip()]
        said = f" AWS CLI: {lines[-1].strip()}" if lines else ""
        return (
            "Could not reach the LAION-fMRI bucket on S3. Check the "
            "internet connection (and any proxy settings), then try "
            f"again.{said}"
        )
