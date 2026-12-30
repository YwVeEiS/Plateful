// Pre-print check (lib/precheck.js, components/PreCheck.svelte).
export default {
  precheck: {
    title: 'Before printing',
    count_one: '1 note',
    count: '{n} notes',
    hide: "Don't show again",
    hidden_one: '1 note hidden',
    hidden: '{n} notes hidden',
    show_all: 'Show again',
    hidden_toast: 'Hidden. You can show it again under More › Help & notes.',
    settings_header: 'Notes after slicing',
    settings_on: 'Show notes before printing',
    settings_footer:
      'Tips on build plate, material, supports and more. Real problems like a nozzle that is too soft always show. Applies to your account on all devices.',
    settings_show_hidden: 'Show hidden notes again',
    settings_shown: 'All notes show again',
    applied: 'Applied',
    fix_plate: 'Use {plate}',
    fix_tool: 'Use the external spool',
    fix_supports: 'Supports on',
    fix_brim: 'Brim on',
    nozzle: 'The nozzle is too soft for fibre filament.',
    nozzle_why:
      'Carbon or glass fibres wear out a brass nozzle within hours. Fit a hardened nozzle or change the nozzle type in the printer settings. Until then Plateful holds the print.',
    bed: '{mat} does not suit {plate} well.',
    bed_why_stick:
      'On smooth PEI the material welds on and can tear out the surface when you take it off. If you want smooth: apply a thin layer of glue stick as a release first.',
    bed_why_cold:
      'Cool Plate and SuperTack are made for low bed temperatures and do not get hot enough for this material. The part comes loose or warps. Plateful heats the plate only as far as it is made for.',
    bed_why_profile:
      'The filament profile marks this plate as unsuitable. Plateful heats the bed to the usual temperature of the filament. Use glue stick or pick another plate.',
    bed_tip: 'Textured is the safe default. Smooth gives a glossy bottom, shimmer an effect bottom.',
    ams: '{mat} in {slot}: soft filament easily jams in the AMS.',
    ams_why:
      'Flexible filament kinks in the long paths of the AMS and blocks. From the external spool it runs straight to the toolhead.',
    enclosure: '{mat} needs an enclosure, this printer is open.',
    enclosure_why:
      'The material shrinks a lot while cooling. In a draught it lifts off the bed or cracks between layers. Close the windows, use a brim, and ideally put a hood or a box over the printer.',
    damp: 'The AMS with {slot} is damp, {mat} takes up water.',
    damp_why:
      'Damp filament crackles, strings and turns brittle. Dry it first (about {temp} °C, {hours} h) and replace the desiccant in the AMS.',
    supports: 'The model has overhangs, supports are off.',
    supports_why: 'Overhangs flatter than about 45° sag or fall off without supports.',
    brim: 'Small contact area and no brim.',
    brim_tall: 'Tall and narrow, and no brim.',
    brim_why:
      'A brim is a thin rim around the part. It adds grip so it does not tip over or come loose, and breaks off afterwards.',
    tall: 'Tall and narrow: the part may wobble.',
    tall_why: 'The higher it gets, the more it sways. Print slower or, if possible, lying down. A brim is already on.',
    orca_bed_hot: 'The bed is hotter than the filament can take.',
    orca_bed_hot_why:
      'In a closed printer the heat builds up, the filament softens before the nozzle and clogs it. Open the door or take off the lid.',
    orca_timelapse: 'The timelapse does not suit this print.',
    orca_timelapse_why:
      'When printing object by object the printer cannot take a normal timelapse. Turn the timelapse off or print everything together.',
    orca_floating: 'Some parts float in the air.',
    orca_floating_why:
      'These spots have nothing below them and are printed into thin air. Turn on supports or lay the model differently.',
    orca_empty: 'The model has empty layers.',
    orca_empty_why:
      'Material is missing between two parts, the upper part would have no hold. Check that the model sits on the bed properly.',
    orca_thin: 'Some walls are very thin.',
    orca_thin_why: 'Walls thinner than one line of the nozzle come out patchy or go missing.',
    shared_slot: 'Different colours share one slot ({slots}). They all come out in the colour of the loaded spool.',
    shared_slot_why:
      'The spool is not swapped during the print. Turn on “Swap during the print” if the printer can do it, or map the colours to other slots.',
    profile_none: 'No profile for {mat} on this printer: sliced with the PLA profile ({profile}).',
    profile_none_why:
      'Temperatures and speeds of PLA hardly ever suit {mat}. Pick a filament profile for the slot (tap the slot on the printer) before printing.',
    profile_family: 'No profile of its own for {mat}: sliced with {profile}.',
    profile_family_why:
      'The printer has no profile for this material, so Plateful took the closest related one. If the print does not come out well, pick another filament profile for the slot.',
    orca_other: 'Orca reports: {msg}',
    orca_other_why: 'A warning from the slicer. It does not stop the print.',
  },
};
