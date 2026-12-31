import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.Security;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Date;
import java.util.List;

import kz.gov.pki.kalkan.jce.provider.KalkanProvider;
import kz.gov.pki.kalkan.jce.provider.cms.CMSSignedData;
import kz.gov.pki.kalkan.jce.provider.cms.SignerInformation;
import kz.gov.pki.kalkan.pkix.checker.KNCAOCSPChecker;
import kz.gov.pki.kalkan.tsp.TimeStampToken;
import kz.gov.pki.provider.utils.CMSUtil;
import kz.gov.pki.provider.utils.PKIXUtil;


class NcaSdkVerifier {
    private static final KalkanProvider PROVIDER = new KalkanProvider();
    private static final String SIGNING_EKU = "1.3.6.1.5.5.7.3.4";

    private static X509Certificate readCertificate(String path) throws Exception {
        try (InputStream input = Files.newInputStream(Path.of(path))) {
            return (X509Certificate) CertificateFactory.getInstance("X.509", PROVIDER).generateCertificate(input);
        }
    }

    private static boolean validChain(X509Certificate certificate, List<X509Certificate> authorities, Date date) {
        try {
            certificate.checkValidity(date);
            new PKIXUtil(certificate, authorities).withDate(date).validate();
            return true;
        } catch (Exception error) {
            return false;
        }
    }

    private static boolean verifyTimestamp(SignerInformation signer, List<X509Certificate> authorities) {
        try {
            TimeStampToken token = CMSUtil.getTimestampToken(signer, PROVIDER);
            if (token == null || token.getTimeStampInfo().getGenTime().after(new Date())) {
                return false;
            }
            var certificates = token.getCertificatesAndCRLs("Collection", PROVIDER.getName()).getCertificates(token.getSID());
            if (certificates.size() != 1) {
                return false;
            }
            X509Certificate tsaCertificate = (X509Certificate) certificates.iterator().next();
            byte[] imprint = MessageDigest.getInstance(token.getTimeStampInfo().getMessageImprintAlgOID(), PROVIDER).digest(signer.getSignature());
            if (!MessageDigest.isEqual(imprint, token.getTimeStampInfo().getMessageImprintDigest())) {
                return false;
            }
            token.validate(tsaCertificate, PROVIDER.getName());
            return validChain(tsaCertificate, authorities, token.getTimeStampInfo().getGenTime());
        } catch (Exception error) {
            return false;
        }
    }

    public static void main(String[] args) throws Exception {
        Security.addProvider(PROVIDER);
        boolean production = args[0].equals("production");
        System.setProperty(KNCAOCSPChecker.OCSP_RESPONDER_URL_PROP,
                production ? "http://ocsp.pki.gov.kz/" : "http://test.pki.gov.kz/ocsp/");
        X509Certificate root = readCertificate(args[1]);
        X509Certificate intermediate = readCertificate(args[2]);
        root.verify(root.getPublicKey(), PROVIDER.getName());
        intermediate.verify(root.getPublicKey(), PROVIDER.getName());
        List<X509Certificate> authorities = Arrays.asList(root, intermediate);
        List<X509Certificate> timestampAuthorities = new ArrayList<>(authorities);
        for (int index = 3; index + 1 < args.length; index += 2) {
            X509Certificate tsaRoot = readCertificate(args[index]);
            X509Certificate tsaIntermediate = readCertificate(args[index + 1]);
            tsaRoot.verify(tsaRoot.getPublicKey(), PROVIDER.getName());
            tsaIntermediate.verify(tsaRoot.getPublicKey(), PROVIDER.getName());
            timestampAuthorities.add(tsaRoot);
            timestampAuthorities.add(tsaIntermediate);
        }

        byte[] data = System.in.readAllBytes();
        CMSSignedData signed = CMSUtil.parseAsCMS(data);
        var signers = signed.getSignerInfos().getSigners();
        var certificates = signed.getCertificatesAndCRLs("Collection", PROVIDER.getName());
        boolean signaturesValid = !signers.isEmpty();
        boolean chainsValid = !signers.isEmpty();
        boolean ocspValid = !signers.isEmpty();
        boolean timestampsValid = !signers.isEmpty();

        for (Object item : signers) {
            SignerInformation signer = (SignerInformation) item;
            Collection<? extends Certificate> matching = certificates.getCertificates(signer.getSID());
            if (matching.size() != 1 || !(matching.iterator().next() instanceof X509Certificate)) {
                signaturesValid = chainsValid = ocspValid = timestampsValid = false;
                continue;
            }
            X509Certificate cert = (X509Certificate) matching.iterator().next();
            try {
                signaturesValid &= signer.verify(cert, PROVIDER.getName());
            } catch (Exception error) {
                signaturesValid = false;
            }
            List<String> keyUsage = cert.getExtendedKeyUsage();
            boolean chain = keyUsage != null && keyUsage.contains(SIGNING_EKU) && validChain(cert, authorities, new Date());
            chainsValid &= chain;
            if (chain) {
                try {
                    new PKIXUtil(cert, authorities).withOCSP().validate();
                } catch (Exception error) {
                    ocspValid = false;
                }
            } else {
                ocspValid = false;
            }
            timestampsValid &= verifyTimestamp(signer, timestampAuthorities);
        }

        System.out.printf("{\"cryptographicallyVerified\":%b,\"certificateChainVerified\":%b,\"ocspVerified\":%b,\"timestampVerified\":%b}%n",
                signaturesValid, chainsValid, ocspValid, timestampsValid);
    }
}
