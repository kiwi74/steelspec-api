# Cecil Road fixture (M2.6, T6.1)

`cecil-road-register-and-pairing.json` is the RECORDED pairing of the Cecil Road (Smale House) design set
against the shop contract C1159. It was produced on 9 Nov 2026 by reading the shop material lists and the
design coordination set; it is kept here as recorded evidence so the evidence rules can be tested on a job
where the design prints no member lengths.

## What it is, and is not

- The design set (36113 MSC Consulting Group; S102 rev J, S103 rev I, S206 rev B) prints member marks and
  sections, and NO member lengths.
- The shop side (contract C1159, detailer DLR) prints lengths, quantities and assemblies. Every shop value in
  the file is SHOP-OBSERVED. It is never a design value and never a fact about the design.
- Pairing is by section name only. It is not a member match.
- Whether the C1159 shop data may be admitted as evidence at all has NOT been decided by Chad or Blair. The
  reconciliation uses it only to show differences; nothing is resolved from it.
- The shop PDFs are not in this repository. The hashes below say which files the recording was made from.

## Hashes (sha256)

Fixture file at the time it was committed:

    ff88dbfd40a28ca2bb49e3a1f869f0d6b00994c6eaeef332eebe9ee942ee927a  cecil-road-register-and-pairing.json

Design set (the tests check these when the files are present, and skip with a reason when they are not):

    6570d80916671ff8eaf97902d8651d57a17f0157c3ebc2bdcd37f366d1e8947b  36113_26 Cecil Road, Milford_COORDINATION.pdf
    efcb5d631c434081ed1dadf2fe0a06aff601f0a96233ee955ee4f428afaf5021  36113_26 Cecil Road, Milford_DOCUMENT REGISTER.pdf

Shop contract files named in the recording (hashes of the copies found on 23 Nov 2026; the recording does not
say which exact copies were read, so these identify the files, not a guarantee of their state on 9 Nov):

    1b578ed68b6b09fdfccf52c6a72e4a03bdcc1d8dc56fe10c485697d19f2cebb9  FAB.pdf
    7ea431401eb6cbf68a7cfeda177a1e252ff65a23cee9084598bc6de32d4c3c85  FABS ROOF.pdf
    ab063db86ba1ab7dbfc61014e0e2d0e444f67112d74a89c89865f6ad5cb730f3  CRV FOR LEVEL 1.pdf
    172ed644aa942bff78c335527050e362ac096746c00df1f2bf23005bb0dbf730  CRV DRWGS  BLAIR.pdf
    5b732f4c706c79d44a7aabc24f37a45547d5ac332be6aa5fe4b26c5e90028c02  ASSY (1).pdf
    7d6ece8d47ab711afffd95d46b27d70596ab0f4e20610e0ca43f310d6dddccc4  FITS Roof level.pdf
    7616f3027421828123a9642092df6870e21c405b39a31ed5d96019f5a82be9ab  ISO (1).pdf
    67643fededd4394b4a8df25e78ec0d2234cd97d0f0510e0c251aa00fe4a32e01  GA PLAN VIEWS.pdf

The design PDFs and shop PDFs live outside the repository (the `Blair docs` folder).
