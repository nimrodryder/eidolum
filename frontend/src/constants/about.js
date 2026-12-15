// The person behind Eidolum, shown on /about.
//
// photo and bio stay null until Nimrod sends his own: the page leaves out
// anything that is null (never a stock photo or a made-up line).
// photo: a path under frontend/public, e.g. '/about/nimrod.jpg'.
// bio: two or three short sentences in his own words.
export const FOUNDER = {
  name: 'Nimrod Ryder',
  role: 'Built and run by',
  photo: null,
  bio: null,
  links: [
    { label: 'Website', href: 'https://nimrodryder.com' },
    { label: 'Code on GitHub', href: 'https://github.com/nimrodryder/eidolum' },
  ],
};
