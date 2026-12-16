# MÖRK BORG generation audit for v2

This audit records how `scvmbirth` maps the supplied class texts into software. It intentionally separates implemented rules from decisions that still require table-level interpretation.

| Class | Starting-loadout and secondary-roll handling |
| --- | --- |
| Classless | Standard weapon, armor, carrying, and SHIT tables. Two randomly chosen abilities use 4d6 drop lowest. |
| Fanged Deserter | Standard d10 weapon/d4 armor; starting scroll results are rerolled as the class is explicitly unable to use them. Ancient Gore-Hound becomes a 10 HP tracked companion. |
| Gutterborn Scum | d6 weapon/d2 armor. Filthy Fingersmith adds the required lockpicks. |
| Esoteric Hermit | d4 weapon/d2 armor plus a sacred-or-unclean random scroll. Bard adds its harp. Hawk as Weapon becomes an 8 HP tracked companion. Book of Boiling Blood rolls both summoned count and obedience when used. |
| Wretched Royalty | d8 weapon. Armor is selected only from no, light, or medium armor, implementing the required heavy-armor reroll. Two Royal relics are retained as selected features. Poltroon, Barbarister, and Hamfund become structured companions when selected, without invented HP. |
| Heretical Priest | d8 weapon and standard armor handling. One holy item is retained as a selected feature. |
| Occult Herbmaster | d6 weapon/d2 armor and required portable laboratory. Two decoctions are selected and the daily total dose capacity is rolled as d4. |
| Cursed Skinwalker | d6 weapon/d2 armor and one beast form. Transformation restrictions remain in the stored feature/class text. |
| Dead God's Prophet | d4 weapon/d2 armor and two gifts. The source's 3d10 dead-god name is generated into notes. The previously invented “Words of a dead god” equipment entry was removed. |
| Pale One | d6 weapon/d2 armor and one blessing. The Stars Were Right changes starting Omens to d4+2. Membranous Wings forces no armor. The changing random Power is explicitly noted for table resolution. |
| Forlorn Philosopher | d6 weapon/d2 armor, one Tablet of Ochre Obscurity, and one asset. Hegelian Owl becomes a tracked companion with its attack rules; HP is displayed as undefined because the source supplies none. |
| Dire Hunter | Existing d10 weapon, bow, Arcane Quiver, mantle, and two arcane effects are preserved. Daily quiver capacity is rolled as d4. This class's primary source was not among the supplied references. |

## Intentional v2 interpretations and remaining limitations

- Wretched Royalty receives two distinct relics. This is the intentional v2 interpretation of its two d6 starting results.
- Poltroon, Barbarister, and Hamfund are companion rows when selected, but their source provides no HP or general combat stat blocks. They use the same “HP not defined by source” sentinel as the Hegelian Owl.
- The Hegelian Owl source says it is “too quick to hit” and gives no HP. It is stored with zero HP as the sentinel for “HP not defined by source”; sheets render that phrase instead of `0/0`.
- The Pale One's random Power changes at dawn or dusk, but the supplied class page does not specify which global Power table/version the bot should use. The bot records the requirement without choosing a Power.
- The Dire Hunter behavior is preserved from the existing catalog, but its source text was unavailable for independent verification in this audit.
- Generic SHIT results can still produce animals and scrolls. Only explicit class prohibitions and source-backed conditional changes are applied automatically.
- Partial feature automation and manually managed daily limits are accepted v2 boundaries.

Any future expansion of these boundaries should be handled as an explicit product/rules decision rather than an implicit generator change.
