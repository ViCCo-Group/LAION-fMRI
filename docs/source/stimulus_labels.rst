===============
Stimulus Labels
===============

Every stimulus image carries 5 to 15 labels that name what the image
shows, ordered by rank. For example, an image of a cemetery starts with the
label ``gravestone`` and then goes on with ``cemetery``, ``grass`` and
``tree``. Each label also says how many raters saw it in the image, from
seen by most to seen by none. With the :mod:`laion_fmri` data loader, you
can search them and select the matching trials for a participant.

Label finder
============

Type a word to search the label dictionary and its categories. The left
list shows the labels and categories that match its spelling, the right
list labels with a related meaning. Click a label to see its categories,
word sources and number of images, and the line of code that finds its
images (see `Find images`_). Click a category to see its labels and the
line of code that finds all their images (see `Categories`_).

.. raw:: html

   <link rel="stylesheet" href="_static/label_finder/label_finder.css">
   <div id="lf-label-finder" class="lf-finder"><noscript>The label finder needs JavaScript.</noscript></div>
   <script src="_static/label_finder/label_finder.js" defer></script>

The finder holds all 2,986 labels of the dictionary and its 814
categories. The number of images counts the natural images, as
``images_with`` does, and the abstract images are counted separately.

How the labels were made
========================

All labels come from a label dictionary of 2,986 labels. It holds the
THINGS concepts, the MSCOCO categories, words taken from the human captions
of the images (found with spaCy and WordNet, then merged), and a few labels
that raters added. The 113 abstract images were excluded from the label
selection pipeline and later got their own, unrated labels from the
authors, since their content differs strongly from the semantically rich
natural images. Their labels are in the dictionary too.

For each natural image, an automatic pipeline tuned on test images first
picked up to 30 candidate labels from the dictionary. It scored how well
each label matched the image with SigLIP 2 and also used the captions of
the image and WordNet. Claude Opus 5.5 then looked at the image with these
candidates and chose up to 10 labels, the most important first.

Two human online rating studies checked these labels. In the first, the
human raters saw each image with the first 5 labels in random order, and
added what they thought was still missing to describe the full image
content. The second was a captcha task where raters clicked the images
that showed a designated label. Every image and label pair was shown to 4
raters. The share of raters who clicked tells how many raters saw each
label (seen by most, half, few, or none) and sets its rank.
:doc:`metadata_acquisition` describes each step.

Files
=====

Four files in the ``stimuli`` folder next to the metadata describe the
labels, with each JSON sidecar describing the columns of its CSV file of
the same name.

.. code-block:: text

   stimuli/
   ├── task-images_desc-labels.csv            # one row per image and label
   ├── task-images_desc-labels.json
   ├── task-images_desc-labeldictionary.csv   # one row per label
   └── task-images_desc-labeldictionary.json

Image labels
------------

``task-images_desc-labels.csv`` has one row per image and label, that is
194,252 rows for the 25,052 images. These are its first line and the 9 rows of the
cemetery image:

.. code-block:: text

   image_name,label_rank,label,labeled_by,seen_by,share,clicks_good,clicks_bad,noclicks_good,noclicks_bad
   shared_12rep_LAION_cluster_1006_i0.jpg,1,gravestone,model,seen by most,100,2,2,0,0
   shared_12rep_LAION_cluster_1006_i0.jpg,2,cemetery,model,seen by most,100,2,2,0,0
   shared_12rep_LAION_cluster_1006_i0.jpg,3,grass,model,seen by most,100,4,0,0,0
   shared_12rep_LAION_cluster_1006_i0.jpg,4,tree,model,seen by most,100,3,1,0,0
   shared_12rep_LAION_cluster_1006_i0.jpg,5,number,rater,seen by most,100,2,0,0,0
   shared_12rep_LAION_cluster_1006_i0.jpg,6,text,rater,seen by most,75,2,1,1,0
   shared_12rep_LAION_cluster_1006_i0.jpg,7,inscription,model,seen by half,50,2,0,1,1
   shared_12rep_LAION_cluster_1006_i0.jpg,8,tree trunk,model,seen by half,50,1,1,0,2
   shared_12rep_LAION_cluster_1006_i0.jpg,9,stone wall,rater,seen by none,0,0,0,3,1

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Column
     - Meaning
   * - ``image_name``
     - Stimulus file name, as in ``task-images_metadata.csv``. The rows
       follow the order of that file, and the labels of an image are in
       consecutive rows.
   * - ``label_rank``
     - Rank of the label within the image, ``1`` is the first label.
   * - ``label``
     - The label, as listed in the dictionary.
   * - ``labeled_by``
     - Who labeled the image with this label, as of the first rating
       study. ``model`` means this is a label the model chose, either one
       of the model's first 5 labels or a lower ranked model label shown
       in place of a label taken out for a check. ``rater`` means this is a
       label that a rater added. It includes exact dictionary labels that
       a rater typed into the search box without selecting them, and
       labels that the authors matched to words raters typed. ``author``
       marks the abstract labels, the labels of the abstract images.
   * - ``seen_by``
     - How many raters saw the label in the second rating study:
       ``seen by most`` (75% or more clicked it), ``seen by half`` (50
       to 74%), ``seen by few`` (above 0 and below 50%), ``seen by
       none`` (nobody clicked it). Empty for abstract labels.
   * - ``share``
     - Share of raters who clicked the label, in percent. Empty for
       abstract labels.
   * - ``clicks_good``, ``clicks_bad``, ``noclicks_good``,
       ``noclicks_bad``
     - The responses underlying the share, as numbers of raters who
       clicked or did not click the image, split by their quality class
       (good or bad) in the second rating study. Answers of raters
       classed as cheating are left out. Empty for abstract labels.

Label dictionary
----------------

``task-images_desc-labeldictionary.csv`` lists every label once, in
alphabetical order. To showcase five of its 2,986 rows:

.. code-block:: text

   label,word_source,things_id,mscoco_id,things_category,laion_category,n_images
   baby walker,THINGS,walker2,,baby equipment;baby toy,,6
   cemetery,LAION,,,,human-made landscape;location,21
   chihuahua (dog),THINGS,chihuahua,,dog,,13
   dog,THINGS;MSCOCO,dog,dog,animal;pet;domestic animal,,428
   person,MSCOCO,,person,,people,2269

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Column
     - Meaning
   * - ``label``
     - The label, as written in the labels file.
   * - ``word_source``
     - Where the label word comes from, one of ``THINGS``, ``LAION``
       (taken from the captions), ``MSCOCO``, ``rater`` (typed by raters in
       the first rating study) and ``author`` (added for the abstract
       images). A label from two sources names both, separated by ``;``.
   * - ``things_id``
     - The THINGS concept of the label. It can differ from the label,
       for example ``walker2`` for ``baby walker``. Empty when the label
       is not a THINGS concept.
   * - ``mscoco_id``
     - The MSCOCO category of the label. Empty when there is none.
   * - ``things_category``
     - The categories of the THINGS concept (up to 4, separated by
       ``;``), taken from THINGS with a few corrections (see
       :doc:`metadata_acquisition`).
   * - ``laion_category``
     - Categories the authors gave to all other labels, abstract labels
       included (up to 4). A label has THINGS or LAION categories, never
       both.
   * - ``n_images``
     - Number of images that carry the label, abstract images included.

Download and open
=================

Download the four files once (about 16 MB), from Python or from the
command line, then open them with :class:`~laion_fmri.Labels`:

.. code-block:: python

   import laion_fmri

   laion_fmri.download_labels()   # once, into <data_dir>/stimuli/
   labels = laion_fmri.Labels()   # reads the files on first use

.. code-block:: bash

   laion-fmri download-labels

Both use the configured data folder (see
:doc:`laion_fmri_package/initialize`). In Python, ``data_dir=`` names
another folder. Running the download again only fetches files that differ
from the copies on the server. With the stimulus images installed,
``laion_fmri.load_stimuli().labels`` gives the same labels, and every
participant has a view of the labels by trial under ``sub.labels`` (see
`Trials of a participant`_).

Labels of one image
===================

:meth:`~laion_fmri.Labels.list` returns the labels of an image in rank
order, and :meth:`~laion_fmri.Labels.get` returns its rows of the labels
file as a table. Two filters narrow the labels down: ``min_seen_by`` keeps
the labels that at least that many raters saw (``"most"``, ``"half"``,
``"few"`` or ``"none"``), and ``max_rank`` keeps only the first ones.

.. code-block:: python

   image = "shared_12rep_LAION_cluster_1006_i0.jpg"

   labels.list(image)
   # ['gravestone', 'cemetery', 'grass', 'tree', 'number', 'text',
   #  'inscription', 'tree trunk', 'stone wall']

   labels.list(image, min_seen_by="most")
   # ['gravestone', 'cemetery', 'grass', 'tree', 'number', 'text']

   labels.list(image, max_rank=3)
   # ['gravestone', 'cemetery', 'grass']

   labels.get(image, min_seen_by="half")  # its rows as a DataFrame

``labels.metadata`` holds the whole labels file as one table, and
``labels.images()`` lists all 25,052 image names in file order.

Find images
===========

:meth:`~laion_fmri.Labels.images_with` returns the names of all images
that carry a label. Images where it is label 1 come first, then those
where it is label 2, and so on. Images of the same rank keep the file
order. The filters ``min_seen_by`` and ``max_rank`` work here too.

.. code-block:: python

   woman_images = labels.images_with("woman")
   len(woman_images)  # 2824

   len(labels.images_with("woman", min_seen_by="most"))  # 2262
   len(labels.images_with("woman", max_rank=1))  # 800

A search for a label leaves out the labels under it, that is, searching
for the label ``dog`` does not find the images labeled ``puppy``. For
that, you need the category, searched with ``category="dog"``. The
category ``dog`` holds the label ``dog`` and the 22 other labels under
it, such as ``puppy`` or ``chihuahua (dog)``. The category ``people``
holds both single persons and groups of people (see `People`_).
A label that is also a category gives a hint that points to
``category=``.

.. code-block:: python

   len(labels.images_with("dog"))  # 428, with a hint
   len(labels.images_with(category="dog"))  # 440
   len(labels.images_with(category="people", min_seen_by="most"))  # 6940

Some labels carry their meaning in brackets, such as ``chihuahua (dog)``
or ``water (drinkable)``. A search for the word alone finds them too, so
``chihuahua`` works like ``chihuahua (dog)``. A word with several
meanings, such as ``water``, finds all of them and gives a hint that
names them. To search one meaning only, spell the label in full.

.. code-block:: python

   len(labels.images_with("chihuahua"))  # 13, as "chihuahua (dog)"
   len(labels.images_with("water"))  # 1135, both meanings, with a hint
   len(labels.images_with("water (drinkable)"))  # 77

Labels are lower case. An unknown word raises a ``KeyError`` that lists
close matches. :meth:`~laion_fmri.Labels.find` lists every label that
contains a piece of text.

.. code-block:: python

   labels.find("walker")  # ['baby walker', 'walker (mobility aid)']

Categories
==========

Every label has up to 4 categories, from THINGS or given by the authors
(see `Label dictionary`_). Categories can hold other categories: ``food``
holds ``fruit``, which holds ``apple``. A search with ``category=``
follows this nesting all the way down.

.. code-block:: python

   len(labels.categories())  # 814
   labels.categories_of("dog")  # ['animal', 'pet', 'domestic animal']
   labels.members("dog")[:4]
   # ['bulldog (dog)', 'chihuahua (dog)', 'cocker spaniel (dog)',
   #  'collie (dog)']

:meth:`~laion_fmri.Labels.categories` lists all category names.
:meth:`~laion_fmri.Labels.categories_of` gives the
direct categories of a label, as in the dictionary. For a word without
its meaning in brackets, such as ``water``, it gives the categories of
all its labels, with a hint. :meth:`~laion_fmri.Labels.members` gives
every label a category search uses, in alphabetical order.
``labels.dictionary`` holds the whole dictionary as one table.

People
======

Words for people are labels, and some of them are also categories.
``woman``, ``man`` and ``crowd`` are labels. The category ``person`` holds
the labels for single persons, such as ``woman``, ``baby`` or
``astronaut``, and the label ``person`` itself. The category
``group of people`` holds the 8 labels for groups, such as ``crowd``,
``audience`` or ``orchestra``. The category ``people`` holds both.

.. code-block:: python

   labels.categories_of("woman")  # ['person', 'female']
   labels.categories_of("crowd")  # ['group of people', 'people']
   labels.members("group of people")
   # ['audience', 'band', 'choir', 'crowd', 'family portrait',
   #  'mariachi', 'orchestra', 'school class']

   len(labels.images_with("woman"))  # 2824
   len(labels.images_with("person"))  # 2269, the label only, with a hint
   len(labels.images_with(category="person"))  # 8872, single persons
   len(labels.images_with(category="group of people"))  # 1098, groups
   len(labels.images_with(category="people"))  # 9036, both

To find images with single persons but without a group label, take the
group images out of the person images.

.. code-block:: python

   persons = set(labels.images_with(category="person"))
   groups = set(labels.images_with(category="group of people"))
   len(persons - groups)  # 7938

A label for a single person does not mean that the image shows only one
person. An image can carry both ``woman`` and ``man``, or ``woman`` and
``crowd``.

Word sources
============

``word_source=`` keeps only the labels from one word source, one of
``"THINGS"``, ``"MSCOCO"``, ``"LAION"`` (the caption words), ``"rater"``
and ``"author"`` (added for the abstract images). The source of a label
is read from the dictionary.
With ``"THINGS"`` or ``"MSCOCO"``, labels are also shown and searched by
their THINGS or MSCOCO names, so ``baby walker`` becomes ``walker2``. This
helps to match the labels with other data that uses these names.
``word_source`` works with ``list``, ``get``, ``images_with``, ``find``,
``members`` and with ``sub.labels``.

.. code-block:: python

   labels.list(image, word_source="THINGS")
   # ['gravestone', 'grass', 'tree', 'tree_trunk']
   labels.list(image, word_source="LAION")
   # ['cemetery', 'number', 'text', 'inscription', 'stone wall']

   # the label "baby walker", by its THINGS name
   len(labels.images_with("walker2", word_source="THINGS"))  # 6

Subsets and abstract images
===========================

Three more filters select a part of the stimulus set.
``stimuli="shared"`` or ``"unique"`` keeps the images that every
participant saw or that only one participant saw, as in ``get_betas``.
``dataset=`` keeps one or more image sources: ``"LAION"``, ``"THINGS"``,
``"THINGSplus"``, ``"NSD"`` or ``"OOD"``. The subsets are read from the
image names, so they need no stimulus files. The filters also work
without a label or category.

The 113 abstract images are left out of every search by default, so that
the abstract labels do not mix with the labels of the natural images.
``abstract="only"`` finds only them, and ``abstract="include"`` finds
both. When a search finds nothing only because of this default, a
hint says so.

.. code-block:: python

   # animals in the shared images
   len(labels.images_with(category="animal", stimuli="shared"))  # 182

   # the out of distribution images: 258 photos, 113 abstract images
   len(labels.images_with(dataset="OOD"))  # 258
   len(labels.images_with(dataset="OOD", abstract="only"))  # 113

   len(labels.images_with(category="shape"))  # 325
   len(labels.images_with(category="shape", abstract="only"))  # 113

Trials of a participant
=======================

``sub.labels`` links the labels to the trials of one participant. It
needs only the label files and the trial tables of the participant, not
the stimulus images or the betas. ``sub.labels.trial_mask()`` returns one
``True`` or ``False`` per trial, in the row order of
``sub.get_betas(session)``, so ``betas[mask]`` keeps the matching trials.
It takes the same label or category and the same filters as
``images_with``. With ``stimuli=``, the mask has the rows of
``get_betas(session, stimuli=...)``, while ``dataset=`` and ``abstract=``
only set trials to ``False``. Without a session, the mask covers all
trials, with the sessions in the order of ``sub.get_sessions()``. A list
of sessions gives one mask per session.

``sub.labels.list(trial)`` gives the labels of the image shown on a trial,
and ``sub.labels.for_image(trial)`` its rows of the labels file. Like the
other trial accessors, they take the global trial index, a row of
``sub.metadata``.

.. code-block:: python

   sub = laion_fmri.load_subject("sub-01")

   # the labels of the image shown on trial 42
   sub.labels.list(42)
   # ['odometer', 'speedometer', 'number', 'dial', 'text', 'gauge']

   # face ROI betas of the ses-01 trials that showed people
   betas = sub.get_betas(session="ses-01", roi="face")  # 1044 rows
   mask = sub.labels.trial_mask(
       category="people", session="ses-01", min_seen_by="most",
   )
   mask.sum()  # 268
   people_betas = betas[mask]

   # only the shared trials, as get_betas returns them
   betas = sub.get_betas(session="ses-01", stimuli="shared", roi="face")
   mask = sub.labels.trial_mask(
       category="people", session="ses-01", stimuli="shared",
   )
   len(mask)  # 469

   # one mask per session
   masks = sub.labels.trial_mask("woman", session=["ses-01", "ses-02"])

Combining labels with other data
================================

Combine masks
-------------

Masks are NumPy arrays, so ``&`` (and), ``|`` (or) and ``~`` (not)
combine them.

.. code-block:: python

   dog = sub.labels.trial_mask(category="dog", session="ses-01")
   people = sub.labels.trial_mask(category="people", session="ses-01")
   (dog & ~people).sum()  # 5 dog trials without people

Tables of categories
--------------------

One mask per category gives a table with one column per category, by
trial or by image.

.. code-block:: python

   import numpy as np
   import pandas as pd

   cats = ["animal", "food", "people"]

   trials = pd.DataFrame({
       c: sub.labels.trial_mask(category=c, session="ses-01")
       for c in cats
   })
   trials.sum()  # animal 117, food 105, people 356

   names = labels.images()
   images = pd.DataFrame(index=names)
   for c in cats:
       images[c] = np.isin(names, labels.images_with(category=c))
   images.sum()  # animal 2764, food 2388, people 9036

Lists in rank order
-------------------

``images_with`` returns its images in rank order (see `Find images`_).
Python sets lose this order, so filter the list itself.

.. code-block:: python

   dog_images = labels.images_with(category="dog")
   people_images = set(labels.images_with(category="people"))
   no_people = [n for n in dog_images if n not in people_images]
   len(no_people)  # 316

Images, embeddings and PyTorch
------------------------------

Image names are also the keys of the stimulus images and the embeddings.
The PyTorch dataset of a session has the rows of ``get_betas``, so a mask
selects its trials.

.. code-block:: python

   stim = laion_fmri.load_stimuli()
   stim.images.get(no_people[0])  # a PIL image
   stim.embeddings.get("CLIP", no_people).shape  # (316, 1024)

   from torch.utils.data import Subset

   ds = sub.to_torch_dataset(session="ses-01")
   dog_ds = Subset(ds, np.flatnonzero(dog & ~people))

Several participants
--------------------

:func:`~laion_fmri.group.load_subjects` loads several participants, and
``get_shared_betas`` returns the shared trials of each. The shared trials
of a session differ between participants, so each one gets its own mask.

.. code-block:: python

   group = laion_fmri.load_subjects(["sub-01", "sub-03"])
   betas = group.get_shared_betas(session="ses-01", roi="face")
   for sid, sub in group:
       mask = sub.labels.trial_mask(
           category="people", session="ses-01", stimuli="shared",
       )
       betas[sid] = betas[sid][mask]  # sub-01 164, sub-03 151 trials

Good to know
============

* **Unseen labels are kept by default.** Without ``min_seen_by``, every call
  keeps all labels, also the 16,312 rows (8%) that no rater clicked in the
  second study. ``min_seen_by="few"`` or stricter leaves them out.
* **Abstract images are left out by default.** The ``n_images`` column of
  the dictionary counts them, so 151 labels find fewer images than
  ``n_images`` says, and ``stimuli="shared"`` finds 1,379 images instead
  of 1,492. ``abstract="include"`` counts them.
* **Abstract labels have no ratings.** ``min_seen_by`` keeps every
  abstract label, while ``max_rank`` cuts them as usual. ``word_source``
  reads the source of a label from the dictionary, so
  ``word_source="THINGS"`` keeps 36
  abstract labels whose word is a THINGS word, such as ``pie`` for the
  wedges of a Kanizsa figure. The abstract labels ``deeprecon``,
  ``positive control``,
  ``negative control`` and ``comparison`` name the image set, not what the
  image shows.
* **Shape words skip category searches.** The abstract labels ``band``,
  ``cross``, ``donut``, ``frame``, ``octopus``, ``pie`` and ``ring`` name
  shapes. Category searches skip them, also with ``abstract="include"``,
  so ``category="food"`` finds no Kanizsa figure. A search for the label
  itself finds them.
* **Plain words and words with a meaning in brackets.** The plain labels
  ``arrow``, ``diamond``, ``heart``, ``orange``, ``star`` and ``triangle``
  are abstract labels. On the photos, the same words
  carry a meaning in brackets, such as ``orange (fruit)`` or
  ``star (sky)``. A search for a plain word finds the plain label and all
  these labels, with a hint that names them. By default it finds the
  photos only, so ``star`` finds 273 images, and ``abstract="only"``
  finds the 2 abstract images of ``star``.
  ``labels.find("orange", abstract="include")`` lists all spellings.
* **THINGS names that look like other labels.** With
  ``word_source="THINGS"``, the names ``arrow``, ``cooker``, ``diamond``,
  ``orange`` and ``triangle`` mean ``arrow (weapon)``, ``crock pot``,
  ``diamond (gemstone)``, ``orange (fruit)`` and
  ``triangle (musical instrument)``. Without ``word_source``, ``cooker``
  is a label of its own, and the other four words find all their
  spellings, as in the bullet above.
* **Hints in loops.** A loop of label searches over
  ``labels.members(...)`` gives the hints above for some labels. To turn
  them off, wrap the loop in ``warnings.catch_warnings()`` with
  ``warnings.simplefilter("ignore", laion_fmri.LabelHint)``, or search
  once with ``category=``.
  The label ``gopher`` is in the dictionary but on no image, so it gives
  an empty list.
* **Trial numbers count the sessions on disk.** ``sub.labels.list`` and
  ``sub.labels.for_image`` take the global trial index, so it changes when
  more sessions are downloaded. A session folder without its trial table
  stops the calls over all sessions with an error that names the download
  command. To work in one session, pass the names in
  ``sub.get_trial_info(session="ses-01")["label"]`` to ``labels.list``.
  The ``label`` column of the trial tables holds the image name, not a
  label.
* **New downloads need new objects.** After ``download_labels()``, a new
  ``Labels()`` or ``load_subject()`` reads the new files. Objects made
  before keep the old ones.
* **Spelling.** Labels and categories are lower case and spelled as in
  the dictionary, so ``"Dog"`` raises a ``KeyError``. Only the meaning in
  brackets of a label can be left out (see `Find images`_).
  ``min_seen_by``, ``word_source``,
  ``dataset`` and ``abstract`` take any case, and ``stimuli`` is lower case
  as in ``get_betas``.

Summary
=======

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Call
     - Gives
   * - ``laion_fmri.download_labels()``
     - The four label files, in the data folder.
   * - ``labels = laion_fmri.Labels()``
     - The labels of all images, read on first use.
   * - ``labels.list(image)``
     - The labels of one image, in rank order.
   * - ``labels.get(image)``
     - Its rows of the labels file, as a DataFrame.
   * - ``labels.images_with(label)``
     - The images that carry the label, by rank.
   * - ``labels.images_with(category=...)``
     - The images that carry any label of the category.
   * - ``labels.find(text)``
     - The labels that contain the text.
   * - ``labels.categories()``
     - All category names.
   * - ``labels.categories_of(label)``
     - The direct categories of a label.
   * - ``labels.members(category)``
     - Every label a category search uses.
   * - ``labels.metadata``
     - The labels file, as a DataFrame.
   * - ``labels.dictionary``
     - The label dictionary, as a DataFrame.
   * - ``labels.images()``
     - All image names, in file order.
   * - ``sub.labels.list(trial)``
     - The labels of the image shown on a trial.
   * - ``sub.labels.for_image(trial)``
     - Its rows of the labels file.
   * - ``sub.labels.trial_mask(...)``
     - A mask of the trials, in the rows of ``get_betas``.

.. list-table::
   :header-rows: 1
   :widths: 20 55 25

   * - Filter
     - Values
     - Default
   * - ``min_seen_by``
     - ``"most"``, ``"half"``, ``"few"``, ``"none"``
     - all labels
   * - ``max_rank``
     - a whole number
     - all ranks
   * - ``word_source``
     - ``"THINGS"``, ``"MSCOCO"``, ``"LAION"``, ``"rater"``, ``"author"``
     - all sources
   * - ``stimuli``
     - ``"shared"``, ``"unique"``
     - all images
   * - ``dataset``
     - ``"LAION"``, ``"THINGS"``, ``"THINGSplus"``, ``"NSD"``, ``"OOD"``,
       or a list of them
     - all images
   * - ``abstract``
     - ``"exclude"``, ``"only"``, ``"include"``
     - ``"exclude"``

``images_with`` and ``trial_mask`` take all six filters. ``list``, ``get``,
``sub.labels.list`` and ``sub.labels.for_image`` take ``min_seen_by``,
``max_rank`` and ``word_source``. ``find`` takes ``word_source`` and
``abstract``, and ``members`` takes ``word_source``.
