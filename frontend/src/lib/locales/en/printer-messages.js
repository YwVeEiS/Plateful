// "What does this message mean?" (B2): explanations for printer messages on the printer card.
// HMS texts of Bambu printers come from the backend (from Bambu Studio), here the steps per area
// and the common Klipper messages.
export default {
  report: {
    what_to_do: 'What to do?',
    wiki: 'Read more in the Bambu wiki',
    code: 'Code {code}',
    original: 'Printer message: {raw}',
    heater: {
      nozzle: 'The nozzle',
      nozzle_n: 'Nozzle {n}',
      bed: 'The heatbed',
    },
    topic: {
      nozzle_heater: {
        s1: 'Turn the printer off and let the nozzle cool down.',
        s2: 'Check that the hotend cable is plugged in firmly and not damaged.',
        s3: 'If it comes back, read the wiki or ask support.',
      },
      bed_heater: {
        s1: 'Turn the printer off and on again.',
        s2: 'Check that the cable under the bed is plugged in firmly and not pinched.',
        s3: 'If it comes back, read the wiki.',
      },
      fan: {
        s1: 'Turn the printer off and check the fan for strings or dust.',
        s2: 'Turn the fan gently by hand: it should spin freely.',
        s3: 'Check that the fan connector is seated.',
      },
      plate: {
        s1: 'Take the plate off, clean bed and plate and put it back flat.',
        s2: 'Check that nothing is under the plate and the nozzle is clean.',
        s3: 'Then resume or restart the print.',
      },
      motion: {
        s1: 'Check that the toolhead moves freely and nothing is in the way.',
        s2: 'Check the belts: they should be tight, not slack.',
        s3: 'Then run the calibration on the printer.',
      },
      ams: {
        s1: 'Check the filament in that slot: spool turns freely, filament not tangled or broken.',
        s2: 'Check the tube between AMS and toolhead for kinks, cut the filament end straight.',
        s3: 'Load the filament again and choose "Resume" on the printer.',
      },
      camera: {
        s1: 'Look at the print: if it looks fine, resume on the printer.',
        s2: 'If something went wrong, cancel the print and clean the plate.',
        s3: 'Wipe camera and laser gently clean.',
      },
      general: {
        s1: "Read and follow the hint on the printer's display.",
        s2: 'If that does not help: turn the printer off and on again.',
        s3: 'If it comes back, read the wiki.',
      },
    },
    klipper: {
      thermal_runaway: {
        text: 'The temperature got out of control, the printer shut down for safety.',
        s1: 'Let the printer cool down and check that sensor and heater are seated firmly.',
        s2: 'Check the fan: if it blows straight at the nozzle, the nozzle cannot stay hot.',
        s3: 'Then restart the printer.',
      },
      heater_not_heating: {
        text: '{heater} is not heating up fast enough. The printer shut down for safety.',
        s1: 'Restart the printer and heat up again.',
        s2: 'Check that heater and temperature sensor are seated firmly and the cables are intact.',
        s3: 'For the nozzle: fit the silicone sock and check whether the fan blows straight at it.',
      },
      thermistor: {
        text: 'The printer reads an impossible temperature. Usually a temperature sensor is loose or broken.',
        s1: 'Turn the printer off.',
        s2: 'Check plugs and cables of the sensors at nozzle and bed.',
        s3: 'Then restart the printer.',
      },
      move_out_of_range: {
        text: 'The print wants to move outside the build volume.',
        s1: 'Check that the file was sliced for this printer.',
        s2: 'Make the model smaller or move it to the middle of the plate and slice again.',
      },
      must_home: {
        text: 'The printer does not know where the toolhead is.',
        s1: 'Home the printer.',
        s2: 'Then start the print again.',
      },
      extrude_cold: {
        text: 'The nozzle is too cold to print.',
        s1: 'Let the nozzle heat up and try again.',
        s2: 'If it happens during a print: check the nozzle heater.',
      },
      extrude_too_long: {
        text: 'The printer was asked to push too much filament at once and refused.',
        s1: 'Load or unload a smaller amount.',
        s2: 'Slice the file again.',
      },
      probe: {
        text: 'The bed sensor did not trigger as expected.',
        s1: 'Clean nozzle and sensor of filament residue.',
        s2: 'Check that the plate sits correctly.',
        s3: 'Then home again.',
      },
      endstop: {
        text: 'An endstop stays triggered.',
        s1: 'Check whether the toolhead is stuck on the axis or something is in the way.',
        s2: 'Check the endstop cable, then restart the printer.',
      },
      driver: {
        text: 'A motor driver reports an error.',
        s1: 'Turn the printer off and let it cool down.',
        s2: 'Check that the axes move freely and the motor cables are plugged in.',
        s3: 'Then restart the printer.',
      },
      mcu: {
        text: 'The printer lost the connection to its control board.',
        s1: 'Turn the printer off and on again.',
        s2: 'If it happens often: check the cables inside or ask support.',
      },
      filament_runout: {
        text: 'The filament ran out or is not detected.',
        s1: 'Load new filament or check that it reaches the sensor.',
        s2: 'Then choose "Resume" on the printer or here.',
      },
    },
  },
};
