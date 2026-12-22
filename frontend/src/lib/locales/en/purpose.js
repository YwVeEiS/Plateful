// Purpose chips over the basic settings (B8) and the help (ⓘ) for quality, strength, supports, brim and
// build plate. Help per setting as in explain.js: what, when, effect, example.
export default {
  purpose: {
    title: 'What is the print for?',
    p: {
      decor: 'Decor',
      part: 'Functional part',
      test: 'Quick test',
      outdoor: 'Outdoors',
    },
    sets: 'Sets: {list}. You can still change each one.',
    change: {
      quality: 'Quality {v}',
      strength: 'Strength {v}',
      decor: 'Seam at the back, top ironed',
    },
    material: 'Outdoors, {m} is better: it stands up to sun, rain and heat. PLA gets soft and pale in the sun.',
    help: {
      quality: {
        what: 'How fine the print is. Mostly this is the layer height: fine means thin layers.',
        when: 'Fine for figures and parts people look at, fast for brackets and tests, otherwise normal.',
        effect:
          'Finer: smoother curves, but it takes much longer. Faster: the layers show more, but the print is done sooner.',
        example: 'A figure in fine, a cable clip in fast.',
      },
      strength: {
        what: 'How many walls the part gets and how densely it is filled inside.',
        when: 'Strong for parts that carry or hold something. Light for decor and tests.',
        effect:
          'Stronger: takes more load, but needs more filament and time. Lighter: saves material, breaks more easily.',
        example: 'A shelf bracket in strong, a vase in light.',
      },
      supports: {
        what: 'Supports hold up parts that hang in the air. You break them off after printing.',
        when: 'When the model has overhangs steeper than about 45°, or bridges with nothing underneath.',
        effect:
          '"Automatic" only builds from the plate, "everywhere" also on the model itself. Supports make the underside rougher and take longer.',
        example: 'The outstretched arm of a figure needs supports, a cube does not.',
      },
      adhesion: {
        what: 'The brim is a flat rim around the first layer. It gives the part more area on the plate.',
        when: 'For small footprints, tall thin parts, and ABS, ASA or nylon, which like to lift at the corners.',
        effect: 'With a brim the part sticks better and warps less. You peel the rim off afterwards.',
        example: 'A tall, thin tower or an ASA box: brim on.',
      },
      bed: {
        what: 'Which build plate is in the printer right now. The bed temperature follows it.',
        when: 'Whenever you swap the plate. It must match the plate in the printer.',
        effect:
          "The underside takes on the plate's surface: textured is matte and grippy, smooth is glossy, shimmer sparkles.",
        example: 'A sign with a glossy back: smooth plate.',
      },
    },
  },
};
