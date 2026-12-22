// Explanations for the settings (ⓘ after every field in "Advanced" and in the profile editor).
// Per Orca key: what = What does it do?, when = When to change it?, effect = What happens with more/less?,
// example = one example. Plain language, short sentences, no jargon without an explanation.
export default {
  explain: {
    open: 'About {name}',
    what: 'What does it do?',
    when: 'When to change it?',
    effect: 'What happens then?',
    example: 'Example',
    f: {
      // Quality
      layer_height: {
        what: 'How thick each printed layer is. The model is built layer by layer from the bottom up.',
        when: 'When the print should look finer or be done sooner.',
        effect:
          'Thinner layers: smoother curves and slopes, but the print takes longer. Thicker layers: faster, but the steps show more.',
        example: '0.2 mm fits almost always. 0.12 mm for figures, 0.28 mm for quick brackets.',
      },
      initial_layer_print_height: {
        what: 'How thick the very first layer on the bed is.',
        when: 'Rarely. At most when the first layer doesn’t stick well.',
        effect:
          'A bit thicker forgives an uneven bed and sticks better. Too thin can leave gaps or the nozzle scrapes the bed.',
        example: '0.2 mm is the usual value for a 0.4 mm nozzle.',
      },
      seam_position: {
        what: 'Where each loop of the outer wall starts and ends. A small seam stays visible at that spot.',
        when: 'When the seam is on a side people will see.',
        effect:
          '“Aligned” and “Back” put the seam in one line, often on an edge. “Random” spreads small dots over the whole surface.',
        example: 'For a vase pick “Back” and turn the nice side to the front.',
      },
      ironing_type: {
        what: 'Ironing: after the top layer the hot nozzle passes over it once more with very little material and smooths it.',
        when: 'When flat tops should be really smooth, e.g. signs or lids.',
        effect: 'Smoother, almost shiny tops. The print takes noticeably longer. Does little on rounded tops.',
        example: '“Topmost only” for a name sign with a flat top.',
      },
      wall_generator: {
        what: 'How walls are calculated. “Arachne” adapts the line width, “Classic” always prints lines of the same width.',
        when: 'Rarely. Arachne is usually better for fine details and text.',
        effect:
          'Arachne fills narrow spots more cleanly and leaves fewer gaps. Classic is sometimes a little more even on simple, boxy parts.',
        example: 'Raised text with thin strokes: Arachne.',
      },
      fuzzy_skin: {
        what: 'Fuzzy skin: the nozzle jitters slightly along the outer wall. The sides look matte and feel grippy.',
        when: 'For handles or to hide layer lines.',
        effect:
          'Rough and grippy instead of smooth. Dimensions get a little less exact, the print takes a little longer.',
        example: 'A tool handle that shouldn’t slip out of your hand.',
      },
      elefant_foot_compensation: {
        what: 'The first layer gets squished a bit wider than the rest. That’s called elephant foot. This value makes it a little smaller to make up for it.',
        when: 'When parts have a small bulge at the bottom and don’t fit together.',
        effect: 'More: the bottom edge gets narrower. Too much: a small notch appears at the bottom.',
        example: '0.1 to 0.15 mm is usually enough.',
      },
      xy_hole_compensation: {
        what: 'Makes holes in the model a bit bigger (or smaller with a minus), per side. Printed holes usually come out a little too tight.',
        when: 'When pins, screws or parts don’t fit into the holes. The fit test under Calibrate shows the right value.',
        effect: 'More: holes get wider, parts sit looser. Too much: they wobble.',
        example: '0.1 to 0.2 mm when a part is designed without clearance.',
      },
      // Walls and infill
      wall_loops: {
        what: 'How many lines side by side make up the outer wall.',
        when: 'When a part should be stronger. Walls add more strength than more infill.',
        effect:
          'More walls: clearly stronger, uses more material and time. Fewer: lighter and faster, but more fragile.',
        example: '2–3 walls are enough for decor, 4–5 for brackets and parts with screws.',
      },
      top_shell_layers: {
        what: 'How many solid layers make up the top.',
        when: 'When you can see holes or the infill pattern through the top.',
        effect: 'More: closed, smooth top. Fewer: saves material, but the top can get holes.',
        example: 'With little infill (10 %) better use 5 instead of 3 top layers.',
      },
      bottom_shell_layers: {
        what: 'How many solid layers make up the bottom.',
        when: 'When the bottom should be stronger or more watertight.',
        effect: 'More: solid, tight bottom. Fewer: saves a little material.',
        example: 'More bottom layers for a flower pot so it stays watertight.',
      },
      sparse_infill_density: {
        what: 'How full the inside of the model is printed. 0 % is hollow, 100 % is completely solid.',
        when: 'When the part has to carry load, or to save material and time.',
        effect: 'More: stronger and heavier, needs more time and filament. Less: lighter and faster.',
        example: '10–15 % for decor, 20–30 % for everyday parts, 40 % and more only for heavily loaded parts.',
      },
      sparse_infill_pattern: {
        what: 'The shape of the grid inside.',
        when: 'Rarely. The default usually fits.',
        effect:
          'Gyroid and Cubic hold well from all directions. Grid and Line are fast. Lightning only supports the top and is the fastest, but barely takes load.',
        example: 'Gyroid for a bracket, Lightning for a figure.',
      },
      top_surface_pattern: {
        what: 'The pattern used to fill the topmost layer.',
        when: 'When the top is a visible surface.',
        effect:
          'Monotonic gives an even surface without stripes. Concentric follows the shape, e.g. circles. The other patterns are mostly a matter of taste.',
        example: 'The top of a round coaster: Concentric.',
      },
      only_one_wall_top: {
        what: 'On the topmost layer only one wall is printed instead of all walls.',
        when: 'When the top should look nicer, especially with text or patterns.',
        effect: 'More room for the top pattern, so tops usually look nicer. Hardly changes the strength.',
        example: 'Turn it on for a lid with a logo.',
      },
      detect_thin_wall: {
        what: 'Also prints walls narrower than two lines instead of leaving them out.',
        when: 'When thin spots are missing in the print.',
        effect: 'Fine parts stay. Can cause small irregularities on some models. Usually not needed with Arachne.',
        example: 'Thin fins on a figure are missing: turn it on.',
      },
      // Speed
      outer_wall_speed: {
        what: 'How fast the visible outer wall is printed.',
        when: 'When the sides look messy or the print should be done sooner.',
        effect: 'Slower: cleaner sides. Faster: shorter print time, but more likely ridges or waves.',
        example: 'For a gift, print the outer wall a bit slower.',
      },
      inner_wall_speed: {
        what: 'How fast the inner walls are printed. You won’t see them later.',
        when: 'Rarely. The printer’s default usually fits.',
        effect: 'Faster saves time. Too fast can weaken the walls if the filament can’t melt quickly enough.',
        example: 'Usually keep the default.',
      },
      sparse_infill_speed: {
        what: 'How fast the infill inside is printed.',
        when: 'Rarely. The printer’s default usually fits.',
        effect: 'Faster saves time. Too fast and the filament doesn’t melt enough, then the infill gets weak.',
        example: 'Usually keep the default.',
      },
      top_surface_speed: {
        what: 'How fast the topmost, visible layer is printed.',
        when: 'When the top has stripes or looks rough.',
        effect: 'Slower: smoother top. Faster: shorter print time.',
        example: 'Print the top of a sign slower.',
      },
      initial_layer_speed: {
        what: 'How fast the first layer is printed.',
        when: 'When the first layer doesn’t stick well to the bed.',
        effect: 'Slower: sticks better to the bed. Faster: only saves a few seconds.',
        example: 'Print slower for small parts that come loose.',
      },
      // Supports and adhesion
      support_type: {
        what: 'What the supports under overhangs look like. You break supports off after printing.',
        when: 'When supports are hard to remove or use too much material.',
        effect:
          'Tree: grows like branches to the overhangs, uses less material and comes off more easily. Normal: straight supports, good for large flat overhangs. “Painted only”: only where you marked supports.',
        example: 'A figure with outstretched arms: Tree.',
      },
      support_threshold_angle: {
        what: 'From which slope an overhang gets supports. Measured from the horizontal.',
        when: 'When too many or too few spots get supports.',
        effect: 'Larger angle: more spots get supports. Smaller: fewer supports, flat overhangs may then sag.',
        example: '30° is usual. With well-cooled PLA 25° often works too.',
      },
      support_top_z_distance: {
        what: 'The gap between the support and the model above it.',
        when: 'When supports are hard to remove or the underside looks ugly.',
        effect:
          'Larger: supports come off more easily, the underside gets rougher. Smaller: nicer underside, but the support sticks harder.',
        example: '0.2 mm with PLA is a good start.',
      },
      brim_width: {
        what: 'A flat rim around the model on the first layer. It gives more grip on the bed.',
        when: 'When the part lifts at the corners or is small and tall.',
        effect: 'Wider: holds better, you have more to trim off afterwards. 0: no brim.',
        example: '5 mm for a tall, narrow tower or for ABS and ASA.',
      },
      skirt_loops: {
        what: 'A line around the model with some distance. It doesn’t touch the model and only makes sure the filament flows evenly before the model starts.',
        when: 'Rarely. Most printers already clean the nozzle on their own first.',
        effect: 'More loops: filament flows more reliably, costs a little time. 0: no skirt.',
        example: '1 loop is enough if you want to see whether the first layer runs well.',
      },
      // Filament
      nozzle_temperature: {
        what: 'How hot the nozzle is once the first layer is done.',
        when: 'When layers don’t stick together well, strings appear or the print is shiny where it should be matte.',
        effect:
          'Hotter: layers bond better, but more strings and blobs. Cooler: fewer strings, but parts get more brittle.',
        example: 'PLA usually 200–220 °C, PETG 230–250 °C. Check the values on the spool.',
      },
      nozzle_temperature_initial_layer: {
        what: 'How hot the nozzle is for the first layer.',
        when: 'When the first layer doesn’t stick well.',
        effect: 'A bit hotter helps it stick. Too hot gives a wide, messy first edge.',
        example: 'Often 5 °C more than the normal nozzle temperature.',
      },
      bed_temperature: {
        what: 'How warm the print bed is. A warm bed holds the part in place.',
        when: 'When the part comes loose or the corners lift.',
        effect: 'Warmer: holds better. Too warm for PLA: the bottom gets soft and deforms.',
        example: 'PLA about 55–65 °C, PETG 70–80 °C, ABS and ASA 90–100 °C.',
      },
      fan_max_speed: {
        what: 'How strongly the fan cools freshly printed material at most.',
        when: 'For overhangs that sag, or for parts that warp.',
        effect: 'More cooling: nicer overhangs and bridges. Less: layers bond better, parts warp less.',
        example: 'PLA 100 %, PETG about 50 %, ABS and ASA little or none.',
      },
      fan_min_speed: {
        what: 'How strongly the fan cools at least, once it runs.',
        when: 'Rarely. When large, fast layers need more cooling too.',
        effect: 'More: more cooling on all layers. Less: better bonding between layers.',
        example: 'PLA usually 100 %, PETG rather 20–40 %.',
      },
      filament_flow_ratio: {
        what: 'How much filament is pushed compared to the calculation. 1.0 means exactly as calculated.',
        when: 'When tops have gaps or turn out too thick and bulging. Best found with the flow calibration.',
        effect: 'More: denser surfaces, too much makes them bulge. Less: finer surfaces, too little leaves gaps.',
        example: 'Typically 0.95–1.0. Change in small steps of 0.01–0.02.',
      },
      filament_retraction_length: {
        what: 'How far the filament is pulled back when the nozzle travels over a gap. That way less oozes out.',
        when: 'When fine strings hang between parts. Best found with a calibration.',
        effect: 'More: fewer strings. Too much: gaps after the travel move, in the worst case the nozzle clogs.',
        example: 'Direct drive printers usually 0.5–1 mm.',
      },
      filament_max_volumetric_speed: {
        what: 'How much filament the nozzle can melt per second at most. Slicing slows the print down so it stays below this limit.',
        when: 'With new filament, or when walls get weak at high speed. Best found with a calibration.',
        effect:
          'Higher: faster prints, but if it’s too high the filament doesn’t fully melt and parts get weak. Lower: safe, but slower.',
        example: 'Regular PLA about 15–20 mm³/s, high-speed PLA a lot more.',
      },
      enable_pressure_advance: {
        what: 'Turns on pressure advance. With it the printer makes up for the filament lagging a little when speeding up and slowing down.',
        when: 'When you want to enter your own value from a calibration.',
        effect: 'On: your value below applies. Off: the printer uses its own value.',
        example: 'Turn it on after the pressure advance calibration.',
      },
      pressure_advance: {
        what: 'How strongly the printer makes up for the filament lagging.',
        when: 'When corners have thick bulges or gaps. Best found with the calibration.',
        effect: 'More: sharper corners, too much leaves gaps. Less: corners get rounder and thicker.',
        example: 'PLA often between 0.02 and 0.06.',
      },
      // Bed temperatures per plate (profile editor)
      textured_plate_temp: {
        what: 'The bed temperature on a textured plate (rough PEI surface).',
        when: 'When parts come loose on this plate or are hard to remove.',
        effect: 'Warmer: holds better. Too warm: the bottom gets soft or parts stick too hard.',
        example: 'PLA about 55–65 °C.',
      },
      hot_plate_temp: {
        what: 'The bed temperature on a smooth PEI plate (High Temp Plate).',
        when: 'When parts come loose on this plate or are hard to remove.',
        effect: 'Warmer: holds better. Too warm: the bottom gets soft or parts stick too hard.',
        example: 'PLA about 55–65 °C. PETG sticks very hard to smooth PEI, then use glue as a release layer.',
      },
      cool_plate_temp: {
        what: 'The bed temperature on a Cool Plate. It holds PLA even at a low temperature.',
        when: 'When parts come loose on this plate or are hard to remove.',
        effect: 'Warmer: holds better. Too warm: the bottom gets soft.',
        example: 'PLA about 35–45 °C.',
      },
      eng_plate_temp: {
        what: 'The bed temperature on an Engineering Plate. It’s made for technical filaments like PETG, ABS or nylon.',
        when: 'When parts come loose on this plate or are hard to remove.',
        effect: 'Warmer: holds better. Too warm: the bottom gets soft.',
        example: 'PETG about 70–80 °C, ABS about 90–100 °C.',
      },
      supertack_plate_temp: {
        what: 'The bed temperature on a SuperTack plate. It holds parts especially firmly.',
        when: 'When parts come loose on this plate or are hard to remove.',
        effect: 'Warmer: holds even better. Little heat is usually enough here.',
        example: 'PLA about 35–45 °C.',
      },
      filament_density: {
        what: 'How heavy the filament is per cubic centimetre. Plateful uses it to work out the weight of a print.',
        when: 'Only when the weight in the preview is wrong. The value is often in the data sheet.',
        effect: 'Only changes the weight and cost shown, not the print itself.',
        example: 'PLA about 1.24, PETG about 1.27 g/cm³.',
      },
      filament_cost: {
        what: 'What one kilogram of this filament costs. Plateful uses it to work out the cost of a print.',
        when: 'When you want to see what a print costs.',
        effect: 'Only changes the cost shown, not the print itself.',
        example: 'A 1 kg spool for 20 €: enter 20.',
      },
      filament_retraction_speed: {
        what: 'How fast the filament is pulled back on a retraction.',
        when: 'When strings remain although the retraction length is right, or the seams have gaps. The retraction speed test finds the value.',
        effect: 'Faster: fewer strings. Too fast: the extruder may grind the filament.',
        example: 'Direct drive usually 30 to 40 mm/s.',
      },
      filament_shrink: {
        what: 'Some materials shrink as they cool down. This value says how big a part still is afterwards. Plateful prints it a bit bigger to make up for it.',
        when: 'For ASA, ABS, PA and PC when sizes must be exact. The shrinkage test under Calibrate measures the value.',
        effect: 'Lower: the part is printed a bit bigger. 100 % means no compensation.',
        example: 'ABS often 99.3 to 99.6 %, PLA 100 %.',
      },
      filament_shrinkage_compensation_z: {
        what: 'Like shrinkage compensation XY, but for the height of the part.',
        when: 'Only when the height must be exact too. The shrinkage test measures it as well.',
        effect: 'Lower: the part is printed a bit taller. 100 % means no compensation.',
        example: 'Usually 100 %, for ABS sometimes 99.5 %.',
      },
      // Other
      enable_prime_tower: {
        what: 'A small tower next to the model. At every color change the printer first prints a bit there until the new color comes out clean.',
        when: 'For multi-color prints. With one color you don’t need it.',
        effect: 'On: clean color changes, costs some material and bed space. Off: colors can mix at the start.',
        example: 'A two-color sign: leave it on.',
      },
      enable_arc_fitting: {
        what: 'Curves are sent to the printer as real arcs instead of many short straight lines.',
        when: 'Rarely. Most printers don’t need it.',
        effect: 'Smaller print files. Some printers get small inaccuracies with it, then leave it off.',
        example: 'Usually leave it off.',
      },
      print_sequence: {
        what: 'With several parts on the bed: all parts layer by layer at the same time, or one part completely finished after the other.',
        when: 'When many small parts are on the bed and one failure shouldn’t ruin all of them.',
        effect:
          'Object by object: less travel, a failure only hits one part. Only works with low parts though, because the print head would hit finished parts otherwise.',
        example: 'Ten flat key tags: object by object.',
      },
    },
  },
};
