==========
Quickstart
==========

Quick introduction to the LAION-fMRI dataset. For the full reference of every download path
and option, see :doc:`data_access`.

Install
=======

.. code-block:: bash

   python -m pip install "laion-fmri @ git+https://github.com/ViCCo-Group/LAION-fMRI.git@main"

To install an older version, see :doc:`data_access`.

Point the package at a local data directory (the place every download
will land):

.. code-block:: bash

   mkdir -p ./laion_fmri_data
   laion-fmri config --data-dir ./laion_fmri_data

Download one subject
====================

This pulls the GLMsingle single-trial betas, noise ceilings, ROI masks,
and per-session trial tables for ``sub-01``. The bucket is public, so
the first call asks you to accept the CC0 license; no AWS credentials
needed.

.. code-block:: bash

   laion-fmri download --subject sub-01

Re-running is safe - the downloader is idempotent and only fetches
files whose local size doesn't match the bucket. Pass ``--n-jobs 4``
for faster parallel transfers, or ``--ses ses-01`` to narrow to a
single session.

Load betas in Python
====================

.. code-block:: python

   from laion_fmri import load_subject

   sub = load_subject("sub-01")

   betas = sub.get_betas(session="ses-01")          # (n_trials, n_voxels)
   trials = sub.get_trial_info(session="ses-01")    # pandas DataFrame

The ``trials`` table has one row per beta volume; its ``label`` column
is the stimulus image filename and is the join key to the stimulus
metadata. Restrict by ROI in the same call:

.. code-block:: python

   betas_ffa = sub.get_betas(session="ses-01", roi="FFA1")
   betas_face = sub.get_betas(session="ses-01", roi="face")  # union of face ROIs
   betas_lo = sub.get_betas(session="ses-01", roi="all", nc_threshold=0.2)

The full accessor grammar - categories, mask combinations, surface
ROIs, streaming mode for memory-tight machines - is in
:doc:`laion_fmri_package/load`.

Select trials by image labels
=============================

Every stimulus image has 5 to 15 ranked labels that name what it shows.

.. code-block:: bash

   laion-fmri download-labels

You can look up the labels of an image, top ranked first.

.. code-block:: python

   from laion_fmri import Labels

   labels = Labels()
   labels.list("shared_12rep_LAION_cluster_1006_i0.jpg")
   # ['gravestone', 'cemetery', 'grass', 'tree', 'number', 'text',
   #  'inscription', 'tree trunk', 'stone wall']

Now we want to find the images that carry a certain label, depending on
its prominence in the image. Each search returns a list of image names.
With ``max_rank=1``, we keep only the images where the label is in first
position (i.e., the label most raters saw). Then, ``category=`` also
finds the labels of the superordinate category, such as
``category="dog"`` finds all ``dog`` labels, but also all dog breeds and
the label ``puppy``. Some labels are also superordinate categories. A
warning when searching for the label ``dog`` informs you about ``dog``
also being a category, in case you are interested in the category
``dog``, including all its instances.

.. code-block:: python

   puppies = labels.images_with("puppy")               # 52 image names
   dogs = labels.images_with("dog")                    # 428 image names
   dogs_first = labels.images_with("dog", max_rank=1)  # 167 image names
   all_dogs = labels.images_with(category="dog")       # 440 image names

To select the betas of the trials whose image carries a label, you can
work with a mask. The mask holds one value per trial, ``True`` where the
image of the trial carries the label (here any label of the category
``dog``) and ``False`` otherwise. Without ``session=``, the mask covers
all trials of the participant, across all sessions.

.. code-block:: python

   mask = sub.labels.trial_mask(category="dog")
   len(mask)   # 31856, one value per trial of all sessions
   mask.sum()  # 464, the trials that showed a dog

With ``session=``, the mask covers only the trials of that session, in
the same order as the betas of that session. ``betas[mask]`` then keeps
the betas of the matching trials, here from the ses-01 betas loaded
above.

.. code-block:: python

   mask = sub.labels.trial_mask(category="dog", session="ses-01")
   len(mask)                # 1044, one value per trial of ses-01
   dog_betas = betas[mask]  # (13, n_voxels), the 13 dog trials of ses-01

:doc:`stimulus_labels` has the label finder, all filters and more
examples.

Get the stimulus images
=======================

Stimulus images require accepting a Data Use Agreement. The package
walks you through the form on first request and caches the resulting
access token for subsequent calls:

.. code-block:: bash

   laion-fmri download-stimuli

Then load them in Python:

.. code-block:: python

   from laion_fmri import load_stimuli

   stim = load_stimuli()
   stim.metadata.head()                                 # pandas DataFrame
   img = stim.image("shared_12rep_LAION_cluster_1003_i0.jpg")  # PIL.Image

Pretrained image embeddings (OpenCLIP, DINOv2, PE Core, SigLIP2) are
public and do not need the DUA:

.. code-block:: bash

   laion-fmri download-embeddings

.. code-block:: python

   from laion_fmri import load_embeddings
   emb = load_embeddings("CLIP")
   emb["CLIP"][0]                                       # (1024,) float16

Next Steps
==========

* :doc:`dataset_at_a_glance` - full dataset overview and "what files do I need"
* :doc:`glmsingle_betas` - details on the beta estimates and noise ceilings
* :doc:`stimulus_data` - stimulus set, image metadata, and image access
* :doc:`stimulus_derivatives` - embeddings, captions, and segmentations
* :doc:`stimulus_labels` - labels of every image, label search, and trial masks
* :doc:`train_test_splits` - predefined train/test partitions
* :doc:`laion_fmri_package/load` - full ``Subject`` API reference
* :doc:`faq` - common questions
