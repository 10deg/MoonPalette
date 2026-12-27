// Attach the project's original multi-size icon and Chinese version information.
import { readFileSync, writeFileSync } from 'node:fs';
import { NtExecutable, NtExecutableResource, Data, Resource } from 'resedit';
const [binary, ico, version] = process.argv.slice(2);
const exe = NtExecutable.from(readFileSync(binary));
const res = NtExecutableResource.from(exe);
const icons = Data.IconFile.from(readFileSync(ico)).icons.map((entry) => entry.data);
Resource.IconGroupEntry.replaceIconsForResource(res.entries, 1, 2052, icons);
const vi = Resource.VersionInfo.createEmpty();
vi.lang = 2052;
vi.setFileVersion(version, 2052);
vi.setProductVersion(version, 2052);
vi.setStringValues(
  { lang: 2052, codepage: 1200 },
  {
    ProductName: 'MoonPalette',
    FileDescription: 'MoonPalette',
    OriginalFilename: 'MoonPalette.exe',
    InternalName: 'MoonPalette',
  },
);
vi.outputToResourceEntries(res.entries);
res.outputResource(exe);
writeFileSync(binary, Buffer.from(exe.generate()));
